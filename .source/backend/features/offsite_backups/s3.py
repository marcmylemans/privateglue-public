"""The four things PrivateGlue asks of S3-compatible storage: put, get, list and delete.

Written with ``requests`` and AWS Signature Version 4, so no extra library is needed. Addresses
are "path style" (https://endpoint/bucket/key), which Backblaze B2, Cloudflare R2, MinIO and
Amazon S3 all accept. The secret key is only used to sign: it is never sent.
"""
import hashlib
import hmac
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

import requests

from backend.features.notifications import targets

TIMEOUT = (10, 300)  # seconds to connect, seconds without any progress
_EMPTY = hashlib.sha256(b"").hexdigest()


class S3Error(Exception):
    """The storage said no, or could not be reached. The message is plain and safe to show."""


def guess_region(endpoint):
    """The region that belongs to an address, for the providers where the address says it."""
    host = urlsplit(endpoint).hostname or ""
    if host.endswith(".r2.cloudflarestorage.com"):
        return "auto"
    named = re.match(r"s3[.-]([a-z]{2}(?:-[a-z]+)+-\d+)\.(?:backblazeb2|amazonaws)\.com$", host)
    return named.group(1) if named else "us-east-1"


def _quote(text, safe=""):
    return quote(text, safe=safe + "-_.~")


def _hmac(key, text):
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).digest()


def sign(method, host, path, query, payload_hash, region, access_key, secret_key, now, extra=None):
    """The headers that sign one request. ``path`` is already encoded, ``query`` is a dict."""
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    headers = {"host": host, "x-amz-content-sha256": payload_hash, "x-amz-date": stamp}
    headers.update({name.lower(): value for name, value in (extra or {}).items()})
    names = ";".join(sorted(headers))
    canonical = "\n".join([
        method, path,
        "&".join(f"{_quote(k)}={_quote(v)}" for k, v in sorted(query.items())),
        "".join(f"{name}:{headers[name].strip()}\n" for name in sorted(headers)),
        names, payload_hash])
    scope = f"{stamp[:8]}/{region}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope,
                         hashlib.sha256(canonical.encode("utf-8")).hexdigest()])
    key = ("AWS4" + secret_key).encode("utf-8")
    for part in (stamp[:8], region, "s3", "aws4_request"):
        key = _hmac(key, part)
    signature = hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    headers["Authorization"] = (f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
                                f"SignedHeaders={names}, Signature={signature}")
    return headers


class Bucket:
    def __init__(self, endpoint, region, name, access_key, secret_key):
        parts = urlsplit(endpoint)
        self.scheme, self.host = parts.scheme, parts.netloc.lower()
        default = ":443" if self.scheme == "https" else ":80"
        if self.host.endswith(default):
            self.host = self.host[:-len(default)]
        self.region = region or guess_region(endpoint)
        self.name, self.access_key, self.secret_key = name, access_key, secret_key

    def _request(self, method, key="", query=None, data=None, payload_hash=_EMPTY, stream=False):
        path = "/" + _quote(self.name) + (("/" + _quote(key, "/")) if key else "")
        query = query or {}
        headers = sign(method, self.host, path, query, payload_hash, self.region, self.access_key,
                       self.secret_key, datetime.now(timezone.utc))
        url = f"{self.scheme}://{self.host}{path}"
        if query:
            url += "?" + "&".join(f"{_quote(k)}={_quote(v)}" for k, v in sorted(query.items()))
        try:
            if targets.public_only():  # a shared server: never an address next to it
                if self.scheme != "https":
                    raise S3Error("The storage address must start with https://")
                targets.check_url(url)
                send = targets.http_session().request
            else:
                send = requests.request
            answer = send(method, url, headers=headers, data=data, stream=stream,
                          timeout=TIMEOUT, allow_redirects=False)
        except targets.TargetRefused as exc:
            raise S3Error(str(exc)) from None
        except requests.exceptions.SSLError:
            raise S3Error("The certificate of the storage address is not trusted.") from None
        except requests.RequestException:
            raise S3Error("The storage address could not be reached.") from None
        if answer.status_code >= 300:
            raise S3Error(_explain(answer))
        return answer

    def put(self, key, path):
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(block)
            fh.seek(0)
            self._request("PUT", key, data=fh, payload_hash=digest.hexdigest())

    def get(self, key, path, limit=None):
        with self._request("GET", key, stream=True) as answer:
            try:
                with open(path, "wb") as fh:
                    size = 0
                    for block in answer.iter_content(1024 * 1024):
                        size += len(block)
                        if limit is not None and size > limit:
                            raise S3Error("The storage sent more than the size it listed.")
                        fh.write(block)
            except requests.RequestException:
                raise S3Error("The download stopped halfway.") from None

    def delete(self, key):
        self._request("DELETE", key)

    def list(self, prefix):
        """Every object whose key starts with ``prefix``, as (key, size in bytes)."""
        found, token = [], None
        while True:
            query = {"list-type": "2", "prefix": prefix}
            if token:
                query["continuation-token"] = token
            root = _xml(self._request("GET", query=query).content)
            if root is None or not root.tag.endswith("ListBucketResult"):
                raise S3Error("That address does not answer like S3 storage.")
            space = root.tag[:root.tag.index("}") + 1] if root.tag.startswith("{") else ""
            for item in root.findall(space + "Contents"):
                found.append((item.findtext(space + "Key") or "",
                              int(item.findtext(space + "Size") or 0)))
            token = root.findtext(space + "NextContinuationToken")
            if root.findtext(space + "IsTruncated") != "true" or not token:
                return found


def _xml(content):
    try:
        return ET.fromstring(content)
    except ET.ParseError:
        return None


def _explain(answer):
    """A sentence for a refusal. Only the error code is taken from the answer: its text is
    whatever the other side chose to send."""
    root = _xml(answer.content[:4000])
    code = (root.findtext("Code") if root is not None else None) or ""
    if not re.fullmatch(r"[A-Za-z0-9]{1,60}", code):
        code = ""
    known = {"InvalidAccessKeyId": "The access key is not known there.",
             "SignatureDoesNotMatch": "The secret key or the region is not right.",
             "NoSuchBucket": "That bucket does not exist.",
             "NoSuchKey": "That file is not in the bucket.",
             "AccessDenied": "These keys are not allowed to do this in this bucket.",
             "EntityTooLarge": "The file is too large for this storage."}
    if code in known:
        return known[code]
    return f"The storage answered with error {answer.status_code}{' (' + code + ')' if code else ''}."
