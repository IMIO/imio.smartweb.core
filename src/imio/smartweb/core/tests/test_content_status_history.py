# -*- coding: utf-8 -*-

from DateTime import DateTime
from imio.smartweb.core.interfaces import IImioSmartwebCoreLayer
from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_INTEGRATION_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from plone import api
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from plone.protect.authenticator import createToken
from zope.interface import alsoProvides


class TestContentStatusHistoryView(ImioSmartwebTestCase):
    """The "State > Advanced" form (WEB-4550)."""

    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    def setUp(self):
        self.portal = self.layer["portal"]
        self.request = self.layer["request"]
        alsoProvides(self.request, IImioSmartwebCoreLayer)
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.folder = api.content.create(
            container=self.portal,
            type="imio.smartweb.Folder",
            id="folder",
        )
        self.page = api.content.create(
            container=self.folder,
            type="imio.smartweb.Page",
            id="deces",
        )

    def save(self, effective="", expiration="", include_children=False, paths=None):
        """Save the form as a browser does on a page: pages are folderish, so the
        form goes through folder_publish. The state stays as it is."""
        page_path = "/".join(self.page.getPhysicalPath())
        if paths is None:
            paths = [page_path]
        self.request.environ["REQUEST_METHOD"] = "POST"
        self.request.form.update(
            {
                "orig_paths": [page_path],
                "form.widgets.effective_date": effective,
                "form.widgets.expiration_date": expiration,
                "form.submitted": "1",
                "form.button.FolderPublish": "Save",
                "_authenticator": createToken(),
            }
        )
        view = self.page.restrictedTraverse("@@content_status_history")
        view(
            workflow_action=api.content.get_state(self.page),
            paths=paths,
            include_children=include_children,
        )

    def test_shows_the_dates_of_the_item(self):
        self.page.setEffectiveDate(DateTime(2025, 12, 29, 11, 17))
        self.page.setExpirationDate(DateTime(2027, 1, 1, 0, 0))

        html = self.page.restrictedTraverse("@@content_status_history")()

        self.assertIn('value="2025-12-29T11:17"', html)
        self.assertIn('value="2027-01-01T00:00"', html)

    def test_saves_a_typed_date_in_the_server_time_zone(self):
        self.save(effective="2026-12-08T10:05")

        # Where the server runs in UTC, a date stored without a time zone falls
        # on the same instant, and only the time zone check catches the bug.
        self.assertEqual(self.page.effective_date, DateTime(2026, 12, 8, 10, 5))
        self.assertFalse(self.page.effective_date.timezoneNaive())

    def test_keeps_an_untouched_date_off_the_sub_items(self):
        # A section takes the dates the form applies to its page when the
        # sub-items are included: dated alike, it vanishes from the page.
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionText",
            title="Démarches",
        )
        self.page.setEffectiveDate(DateTime(2025, 12, 29, 11, 17))

        self.save(effective="2025-12-29T11:17", include_children=True)

        self.assertIsNone(section.effective_date)
        self.assertEqual(self.page.effective_date, DateTime(2025, 12, 29, 11, 17))

    def test_clears_an_emptied_date(self):
        self.page.setExpirationDate(DateTime(2027, 1, 1, 0, 0))

        self.save(expiration="")

        self.assertIsNone(self.page.expiration_date)

    def test_keeps_an_emptied_date_when_the_form_is_refused(self):
        self.page.setExpirationDate(DateTime(2027, 1, 1, 0, 0))

        # The page unticked in the list of items: nothing is saved.
        self.save(expiration="", paths=[])

        self.assertEqual(self.page.expiration_date, DateTime(2027, 1, 1, 0, 0))
