# -*- coding: utf-8 -*-

from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_FUNCTIONAL_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from plone import api
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from zope.component import queryMultiAdapter


class TestSectionTimestampedPublications(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_FUNCTIONAL_TESTING

    def setUp(self):
        self.request = self.layer["request"]
        self.portal = self.layer["portal"]
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Page",
        )

    def test_items_without_publication(self):
        # The edit form stores None when the editor selects no publication
        api.content.create(
            container=self.page,
            type="imio.smartweb.SectionTimestampedPublications",
            title="Publications du conseil",
            related_timestamped_publications=None,
        )
        view = queryMultiAdapter((self.page, self.request), name="full_view")()
        self.assertNotIn("section_error_txt", view)
        self.assertIn("Publications du conseil", view)
