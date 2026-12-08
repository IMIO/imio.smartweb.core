# -*- coding: utf-8 -*-
"""The "State > Advanced" form (content_status_history), fixed for WEB-4550.

plone.app.content 5.0.1 has two bugs in this form:

- its date fields ignore the item, so they always show empty;
- a date typed there reaches content_status_modify as the raw string of the
  datetime-local input ("2026-12-08T10:05"), which DateTime reads as UTC: in
  Brussels, the date takes effect one hour late (two in summer).

Remove this module once plone.app.content fixes them.
"""

from datetime import datetime
from DateTime import DateTime
from plone.app.content.browser import content_status_history as base

DATE_SETTERS = {
    "effective_date": "setEffectiveDate",
    "expiration_date": "setExpirationDate",
}


def as_shown(date):
    """A stored DateTime as the edit form shows it: naive, to the minute."""
    if date is None:
        return None
    return datetime(*date.parts()[:5])


class DatesForm(base.ContentStatusHistoryDatesForm):
    """The dates form, filled in with the dates of the item."""

    ignoreContext = False

    def getContent(self):
        return {name: as_shown(getattr(self.context, name)) for name in DATE_SETTERS}


class ContentStatusHistoryView(base.ContentStatusHistoryView):

    def __init__(self, context, request):
        super().__init__(context, request)
        # Replaces the dates form of the base view, which ignores the item.
        self.dates_form = DatesForm(context, request)
        self.dates_form.updateWidgets()

    def __call__(
        self,
        workflow_action=None,
        paths=[],
        comment="",
        effective_date=None,
        expiration_date=None,
        include_children=False,
        *args,
    ):
        # The publisher passes the form to these arguments by name: keep them.
        if self.saves(workflow_action, paths):
            dates = self.prepare_dates()
            effective_date = dates["effective_date"]
            expiration_date = dates["expiration_date"]
        return super().__call__(
            workflow_action,
            paths,
            comment,
            effective_date,
            expiration_date,
            include_children,
            *args,
        )

    def saves(self, workflow_action, paths):
        """Whether the base view saves the form: a save button, and a valid form."""
        if not (
            self.request.get("form.button.Publish")
            or self.request.get("form.button.FolderPublish")
        ):
            return False
        self.validate(workflow_action=workflow_action, paths=paths)
        return not self.errors

    def prepare_dates(self):
        """Return the dates to hand on: those that changed, in the server's
        time zone, else None.

        The base view hands them on to content_status_modify, for the item and
        for every sub-item. Without a date, content_status_modify reads the
        raw field of the request: a date left as the form showed it is blanked
        there, like the empty field the base form sent, so that it is not
        copied to the sub-items. An emptied date is cleared on the item alone,
        since content_status_modify ignores an empty date.
        """
        dates = dict.fromkeys(DATE_SETTERS)
        typed, errors = self.dates_form.extractData()
        if errors:
            return dates
        shown = self.dates_form.getContent()
        for name, setter in DATE_SETTERS.items():
            date = typed[name]
            if date == shown[name]:
                self.request.form[self.dates_form.widgets[name].name] = ""
            elif date is None:
                getattr(self.context, setter)(None)
            else:
                # The DateTime the edit form stores (plone.app.dexterity's
                # DCFieldProperty): in the server's time zone.
                dates[name] = DateTime(
                    date.year, date.month, date.day, date.hour, date.minute
                )
        return dates
