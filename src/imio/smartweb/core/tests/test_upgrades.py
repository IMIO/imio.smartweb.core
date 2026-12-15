# -*- coding: utf-8 -*-

from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_INTEGRATION_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from imio.smartweb.core.tests.utils import get_json
from imio.smartweb.core.tests.utils import INSTITUTION_URL
from imio.smartweb.core.tests.utils import set_iadeliberations_institution
from imio.smartweb.core.upgrades.upgrades import add_campaignview_to_displayed_types
from imio.smartweb.core.upgrades.upgrades import (
    exclude_timestamped_publications_from_search,
)
from imio.smartweb.core.upgrades.upgrades import index_taxonomy_labels
from imio.smartweb.core.upgrades.upgrades import (
    index_timestamped_publications_titles,
)
from imio.smartweb.core.upgrades.upgrades import migrate_section_default_width
from plone import api
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from Products.CMFCore.indexing import processQueue

import requests_mock


class TestUpgrades(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    def setUp(self):
        self.portal = self.layer["portal"]
        setRoles(self.portal, TEST_USER_ID, ["Manager"])

    def _set_displayed_types_without_campaignview(self):
        displayed_types = api.portal.get_registry_record("plone.displayed_types")
        api.portal.set_registry_record(
            "plone.displayed_types",
            tuple(t for t in displayed_types if t != "imio.smartweb.CampaignView"),
        )

    def test_add_campaignview_to_displayed_types(self):
        self._set_displayed_types_without_campaignview()
        add_campaignview_to_displayed_types(self.portal)
        self.assertIn(
            "imio.smartweb.CampaignView",
            api.portal.get_registry_record("plone.displayed_types"),
        )

    def test_add_campaignview_to_displayed_types_is_idempotent(self):
        add_campaignview_to_displayed_types(self.portal)
        displayed_types = api.portal.get_registry_record("plone.displayed_types")
        self.assertEqual(
            [t for t in displayed_types if t == "imio.smartweb.CampaignView"],
            ["imio.smartweb.CampaignView"],
        )

    def test_add_campaignview_to_displayed_types_without_ideabox(self):
        self._set_displayed_types_without_campaignview()
        portal_types = api.portal.get_tool("portal_types")
        portal_types.manage_delObjects(["imio.smartweb.CampaignView"])
        add_campaignview_to_displayed_types(self.portal)
        self.assertNotIn(
            "imio.smartweb.CampaignView",
            api.portal.get_registry_record("plone.displayed_types"),
        )

    def test_upgrade_1087_to_1088(self):
        fti = api.portal.get_tool("portal_types")["Message"]
        fti.behaviors = tuple(
            b for b in fti.behaviors if b != "imio.smartweb.eguichet_message"
        )
        portal_setup = api.portal.get_tool("portal_setup")
        portal_setup.runAllImportStepsFromProfile(
            "profile-imio.smartweb.core.upgrades:upgrade_1087_to_1088"
        )
        self.assertIn("imio.smartweb.eguichet_message", fti.behaviors)
        self.assertIn(
            "collective.behavior.talcondition.behavior.ITALCondition", fti.behaviors
        )

    def test_upgrade_1088_to_1089(self):
        controlpanel = api.portal.get_tool("portal_controlpanel")
        controlpanel.unregisterConfiglet("undo-transactions")
        self.assertNotIn(
            "undo-transactions", [a.getId() for a in controlpanel.listActions()]
        )
        portal_setup = api.portal.get_tool("portal_setup")
        portal_setup.runImportStepFromProfile(
            "profile-imio.smartweb.core:default", "controlpanel"
        )
        self.assertIn(
            "undo-transactions", [a.getId() for a in controlpanel.listActions()]
        )

    def test_migrate_section_default_width(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            id="page",
        )
        section = api.content.create(
            container=page,
            type="imio.smartweb.SectionText",
            title="Section text",
        )
        section.bootstrap_css_class = None
        migrate_section_default_width(self.portal)
        self.assertEqual(section.bootstrap_css_class, "col-sm-12")

    def test_migrate_section_default_width_is_idempotent(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            id="page",
        )
        section = api.content.create(
            container=page,
            type="imio.smartweb.SectionText",
            title="Section text",
        )
        section.bootstrap_css_class = "col-sm-6"
        migrate_section_default_width(self.portal)
        self.assertEqual(section.bootstrap_css_class, "col-sm-6")

    def test_index_taxonomy_labels(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="My page",
            language="fr",
        )
        page.taxonomy_page_category = ["emploi"]
        page.reindexObject()
        processQueue()
        # an object indexed before the labels were added to SearchableText
        catalog = api.portal.get_tool("portal_catalog")
        catalog._catalog.getIndex("SearchableText").unindex_object(
            catalog.getrid("/".join(page.getPhysicalPath()))
        )
        self.assertEqual(len(api.content.find(SearchableText="Emploi")), 0)
        index_taxonomy_labels(self.portal)
        self.assertEqual(len(api.content.find(SearchableText="Emploi")), 1)

    def test_index_taxonomy_labels_with_missing_object(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="My page",
            language="fr",
        )
        page.taxonomy_page_category = ["emploi"]
        page.reindexObject()
        processQueue()
        # an object removed without being unindexed stays in the catalog
        self.portal._delObject(page.getId(), suppress_events=True)
        catalog = api.portal.get_tool("portal_catalog")
        self.assertEqual(len(catalog(taxonomy_page_category="emploi")), 1)
        index_taxonomy_labels(self.portal)

    def test_exclude_timestamped_publications_from_search(self):
        portal_type = "imio.smartweb.SectionTimestampedPublications"
        types_not_searched = api.portal.get_registry_record("plone.types_not_searched")
        api.portal.set_registry_record(
            "plone.types_not_searched",
            tuple(t for t in types_not_searched if t != portal_type),
        )
        exclude_timestamped_publications_from_search(self.portal)
        exclude_timestamped_publications_from_search(self.portal)
        types_not_searched = api.portal.get_registry_record("plone.types_not_searched")
        self.assertEqual(
            [t for t in types_not_searched if t == portal_type], [portal_type]
        )

    @requests_mock.Mocker()
    def test_index_timestamped_publications_titles(self, m):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="My page",
        )
        # a section added before its publications titles were indexed
        section = api.content.create(
            container=page,
            type="imio.smartweb.SectionTimestampedPublications",
            title="Publications",
            related_timestamped_publications=["8ea91c2b830b486fb4f78b6a91cee882"],
        )
        self.assertEqual(len(api.content.find(SearchableText="chats")), 0)
        set_iadeliberations_institution(m)
        m.get(f"{INSTITUTION_URL}/@search?portal_type=Publication", status_code=500)
        with self.assertLogs("imio.smartweb.core", level="WARNING") as logs:
            index_timestamped_publications_titles(self.portal)
        self.assertIn(section.absolute_url(), "\n".join(logs.output))
        self.assertEqual(len(api.content.find(SearchableText="chats")), 0)
        # iA.Delib answers again: run the upgrade step again, as the log asks
        m.get(
            f"{INSTITUTION_URL}/@search?portal_type=Publication",
            json=get_json("resources/json_iadeliberations_publications.json"),
        )
        index_timestamped_publications_titles(self.portal)
        self.assertEqual(
            {brain.UID for brain in api.content.find(SearchableText="chats")},
            {page.UID(), section.UID()},
        )
