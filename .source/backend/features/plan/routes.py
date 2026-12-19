"""The Plan page under Administration (admins only)."""
from flask import (Blueprint, abort, current_app, flash, g, make_response, redirect, render_template,
                   request, url_for)
from flask_login import login_required

from backend.app_security import content_security_policy
from backend.extensions import limiter
from backend.utils import audit, user_limit
from backend.utils.rbac import admin_required

from . import client

bp = Blueprint("plan", __name__)

STATUS_LABELS = {
    "active": "Active",
    "trialing": "Trial",
    "past_due": "Payment due",
    "unpaid": "Unpaid",
    "canceled": "Cancelled",
    "incomplete": "Waiting for the first payment",
}


def _enabled_or_404():
    if not client.enabled():
        abort(404)


@bp.route("/admin/plan")
@login_required
@admin_required
def plan_page():
    _enabled_or_404()
    info, problem = client.plan()
    count, limit, can_add = user_limit.status()
    response = make_response(render_template("features/plan/plan.html", info=info or {}, problem=problem,
                           count=count, limit=limit, can_add=can_add, no_billing=client.NO_BILLING,
                           status_label=STATUS_LABELS.get((info or {}).get("status", ""), "")))
    # The button posts here, and the answer is a redirect to the payment provider's billing
    # page. Browsers check that redirect against form-action too, so this one page allows it.
    response.headers["Content-Security-Policy"] = content_security_policy(
        getattr(g, "csp_nonce", ""), form_action=[h.rstrip("/") for h in client.BILLING_HOSTS])
    return response


@bp.route("/admin/plan/manage", methods=["POST"])
@login_required
@admin_required
@limiter.limit("10 per minute")
def manage():
    _enabled_or_404()
    if current_app.config.get("DEMO_MODE"):
        flash("The plan cannot be changed in demo mode.", "warning")
        return redirect(url_for("plan.plan_page"))
    url, problem = client.billing_page(url_for("plan.plan_page", _external=True))
    if problem:
        flash(problem, "danger")
        return redirect(url_for("plan.plan_page"))
    audit.record("plan.billing_opened")
    return redirect(url)
