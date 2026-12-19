"""Calls to the provider's account service. Each returns (answer, problem): a dict and None,
or None and a short sentence for people. The token is sent in a header and never logged."""
import os

import requests

TIMEOUT = 8
# Only the billing pages of the payment provider are followed, so a wrong or tampered answer
# can never send an admin somewhere else.
BILLING_HOSTS = ("https://billing.stripe.com/",)


def _settings():
    api = (os.environ.get("PG_ACCOUNT_API") or "").strip().rstrip("/")
    token = (os.environ.get("PG_ACCOUNT_TOKEN") or "").strip()
    return api, token


def enabled():
    api, token = _settings()
    return api.startswith("https://") and len(token) >= 32


NO_BILLING = ("This plan has no online billing page (for example during a free beta). "
              "To change it, contact your PrivateGlue provider.")


def _call(method, path, payload=None):
    data, problem, _status = _request(method, path, payload)
    return data, problem


def _request(method, path, payload=None):
    """(data, problem, HTTP status or None)."""
    api, token = _settings()
    if not enabled():
        return None, "This PrivateGlue has no plan to manage.", None
    try:
        r = requests.request(method, f"{api}/{path}", json=payload, timeout=TIMEOUT,
                             headers={"Authorization": f"Bearer {token}"}, allow_redirects=False)
    except requests.RequestException:
        return None, "The billing service could not be reached. Try again in a few minutes.", None
    if r.status_code != 200:
        return None, "The billing service did not answer as expected. Try again in a few minutes.", r.status_code
    try:
        data = r.json()
    except ValueError:
        return None, "The billing service did not answer as expected. Try again in a few minutes.", 200
    if not isinstance(data, dict):
        return None, "The billing service did not answer as expected.", 200
    return data, None, 200


def plan():
    """{"plan": "Team 5", "status": "active", "renews_on": "2027-01-14",
    "cancel_at_period_end": false, "max_users": 5, "can_manage": true}, any of them may be
    missing. can_manage false: there is no online billing page for this install."""
    return _call("GET", "plan")


def billing_page(return_url):
    """The address of the billing page for this install, or a problem."""
    data, problem, status = _request("POST", "billing-portal", {"return_url": return_url})
    if status in (404, 409):
        # 404: billing is not turned on at all; 409: no billing account for this install yet.
        return None, NO_BILLING
    if problem:
        return None, problem
    url = str(data.get("url") or "")
    if not url.startswith(BILLING_HOSTS):
        return None, "The billing service did not answer as expected. Try again in a few minutes."
    return url, None
