"""Plan: for an install run for you by a provider, a page under Administration that shows the
plan, the users in use against its limit, and a button to change the plan or the billing
details on the provider's own billing page.

Off unless both ``PG_ACCOUNT_API`` (an https address) and ``PG_ACCOUNT_TOKEN`` are set, so a
normal install shows no trace of it. The token only lets this install ask about its own plan;
no payment details or provider keys are ever stored here.

* ``client.py``: the two calls to the account service, with plain error messages.
* ``routes.py``: the page and the button.
"""
from backend.features import Feature

from . import client
from .routes import bp


class Plan(Feature):
    key = "plan"
    name = "Plan"
    order = 95
    blueprint = bp

    def enabled(self):
        return client.enabled()


FEATURE = Plan()
