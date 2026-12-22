"""
Shows people the rules the database keeps (docs/design/spectrum-claims.md §4.3).

The plugin's triggers refuse a transaction with SQLSTATE DW001 and a sentence written for people.
NetBox's pages and API do not know that code, so this middleware does: an error message on the same
page (the form's contents are lost: the database refused after the form was valid), or a 409 with
the sentence on the API. It runs before NetBox's own error handling (NetBox appends plugin
middleware after its own), and the transaction has rolled back by then.
"""

from django.contrib import messages
from django.http import HttpResponseRedirect, JsonResponse

SQLSTATE = "DW001"


def refusal(exception):
    """The sentence of a DW001 refusal anywhere in the exception's causes, or None."""
    while exception is not None:
        if getattr(exception, "sqlstate", None) == SQLSTATE:
            return exception.diag.message_primary
        exception = exception.__cause__
    return None


class DatabaseRuleMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        message = refusal(exception)
        if message is None:
            return None
        if request.path.startswith("/api/") or request.path.startswith("/graphql"):
            return JsonResponse({"detail": message}, status=409)
        messages.error(request, message)
        return HttpResponseRedirect(request.get_full_path())
