# -*- coding: utf-8 -*-
from DateTime import DateTime
from imio.smartweb.core.contents import IPublication
from imio.smartweb.core.contents.sections.views import SectionView
from imio.smartweb.core.tests.utils import get_json
from imio.smartweb.core.tests.utils import INSTITUTION_URL
from imio.smartweb.core.tests.utils import set_iadeliberations_institution
from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_INTEGRATION_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from plone import api
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from plone.dexterity.interfaces import IDexterityFTI
from unittest.mock import patch
from zope.component import createObject
from zope.component import queryUtility
from zope.lifecycleevent import modified

import requests_mock


class TestIADeliberations(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    def setUp(self):
        """Custom shared utility setup for tests."""
        self.portal = self.layer["portal"]
        self.request = self.layer["request"]
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="A Page",
        )
        self.files_section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionFiles",
            title="My files section",
        )
        self.json_publication_raw_mock = get_json(
            "resources/json_iadeliberations_publication.json"
        )

    def test_ct_publication_schema(self):
        fti = queryUtility(IDexterityFTI, name="imio.smartweb.Publication")
        schema = fti.lookupSchema()
        self.assertEqual(IPublication, schema)

    def test_ct_publication_fti(self):
        fti = queryUtility(IDexterityFTI, name="imio.smartweb.Publication")
        self.assertTrue(fti)

    def test_ct_publication_factory(self):
        fti = queryUtility(IDexterityFTI, name="imio.smartweb.Publication")
        factory = fti.factory
        obj = createObject(factory)
        self.assertTrue(
            IPublication.providedBy(obj),
            "IPublication not provided by {0}!".format(
                obj,
            ),
        )

    @patch("imio.smartweb.core.subscribers.get_basic_auth_json")
    @patch("imio.smartweb.core.subscribers.get_value_from_registry")
    def test_ct_publication_adding(self, m_get_institution, m_get_publication):
        m_get_institution.return_value = "https://conseil.staging.imio.be/liege"
        m_get_publication.return_value = self.json_publication_raw_mock
        obj = api.content.create(
            container=self.files_section,
            type="imio.smartweb.Publication",
            linked_publication="ordonnance-concernant-des-mesures-specifiques-en-cas-de-grand-froid",
            id="ordonnance-concernant-des-mesures-specifiques-en-cas-de-grand-froid",
        )
        self.assertTrue(
            IPublication.providedBy(obj),
            "IPublication not provided by {0}!".format(
                obj.id,
            ),
        )
        parent = obj.__parent__
        self.assertIn(
            "ordonnance-concernant-des-mesures-specifiques-en-cas-de-grand-froid",
            parent.objectIds(),
        )
        title_resp = (
            "Ordonnance concernant des mesures spécifiques en cas de grand froid."
        )
        self.assertEqual(obj.title, title_resp)
        desc_resp = "Adopté par M. le Bourgmestre en date 12 décembre 2022"
        self.assertEqual(obj.description, desc_resp)
        url_resp = "https://conseil.staging.imio.be/liege/publications/ordonnance-concernant-des-mesures-specifiques-en-cas-de-grand-froid"
        self.assertEqual(obj.publication_url, url_resp)
        self.assertEqual(obj.publication_category, "Sécurité & Prévention")
        self.assertEqual(
            obj.publication_attached_file.get("filename"), "013400000123949.PDF"
        )

        # check that deleting the object works too
        api.content.delete(obj=obj)
        self.assertNotIn("publication", parent.objectIds())

    def test_attached_file_link_text(self):
        # WEB-4340 : accessible text/title for the downloadable PDF link
        # (title + file type + human readable size + "opens in new tab")
        view = SectionView(self.files_section, self.request)
        item = {
            "title": self.json_publication_raw_mock.get("title"),
            "publication_attached_file": self.json_publication_raw_mock.get("file"),
        }
        self.assertEqual(
            view.attached_file_link_text(item),
            "Ordonnance concernant des mesures spécifiques en cas de grand froid. "
            "(PDF – 117.2 KB – New tab)",
        )
        self.assertEqual(view.attached_file_link_text({"title": "No file"}), "")

    # Fix tests : timestamped publication are now a section, not an item in a file section
    #
    # @patch("imio.smartweb.core.subscribers.get_iadeliberation_json")
    # @patch("imio.smartweb.core.subscribers.get_value_from_registry")
    # def test_publication_view(self, m_get_institution, m_get_publication):
    #     m_get_institution.return_value = "https://conseil.staging.imio.be/liege"
    #     m_get_publication.return_value = self.json_publication_raw_mock
    #     obj = api.content.create(
    #         container=self.files_section,
    #         type="imio.smartweb.Publication",
    #         id="18820593",
    #     )
    #     obj.reindexObject()
    #     title_to_get = (
    #         "Ordonnance concernant des mesures spécifiques en cas de grand froid."
    #     )

    #     view = queryMultiAdapter((self.files_section, self.request), name="full_view")
    #     self.assertIn(title_to_get, view())
    #     self.assertNotIn("013400000123949.PDF", view())

    #     view = queryMultiAdapter((self.files_section, self.request), name="table_view")
    #     self.assertIn(title_to_get, [item[0]["title"] for item in view.items()])
    #     self.assertEqual(
    #         [
    #             item[0]["publication_attached_file"].get("filename")
    #             for item in view.items()
    #         ][0],
    #         "013400000123949.PDF",
    #     )
    #     self.assertEqual(
    #         [item[0]["publication_document_type"] for item in view.items()][0],
    #         "Ordonnance de police administrative",
    #     )
    #     self.assertEqual(
    #         [item[0]["publication_datetime"] for item in view.items()][0],
    #         "2024-08-14T09:14:31",
    #     )

    def test_modified_publication_updates_page(self):
        with requests_mock.Mocker():
            # iA.Delib is not reachable: the subscriber logs the error
            publication = api.content.create(
                container=self.files_section,
                type="imio.smartweb.Publication",
                id="grand-froid",
                linked_publication="grand-froid",
            )
        past = DateTime() - 1
        self.page.setModificationDate(past)
        self.page.reindexObject(idxs=["modified"])
        publication.title = "Mesures en cas de grand froid"
        modified(publication)
        self.assertGreater(self.page.modified(), past)
        brain = api.content.find(UID=self.page.UID())[0]
        self.assertEqual(brain.modified, self.page.modified())

    def searchable_text_uids(self, text):
        return {brain.UID for brain in api.content.find(SearchableText=text)}

    def add_timestamped_publications_section(self, publications):
        return api.content.create(
            container=self.page,
            type="imio.smartweb.SectionTimestampedPublications",
            title="Publications",
            related_timestamped_publications=[
                item["UID"] for item in publications["items"]
            ],
        )

    @requests_mock.Mocker()
    def test_store_timestamped_publications_titles(self, m):
        set_iadeliberations_institution(m)
        publications = get_json("resources/json_iadeliberations_publications.json")
        m.get(f"{INSTITUTION_URL}/@search?portal_type=Publication", json=publications)
        section = self.add_timestamped_publications_section(publications)
        # iA.Delib gives only what the section shows: 3 x 2 published items
        self.assertEqual(m.last_request.qs["review_state"], ["published"])
        self.assertEqual(m.last_request.qs["sort_limit"], ["6"])
        page_and_section = {self.page.UID(), section.UID()}
        # "Règlement relatif à la gestion du parc sauvage des chats" is shown
        self.assertEqual(self.searchable_text_uids("chats"), page_and_section)
        # "Test Oupeye - Ordonnance de Police TITRE" is the 7th: not shown
        self.assertEqual(self.searchable_text_uids("Oupeye"), set())

        # the title changes in iA.Delib
        publications["items"][1]["title"] = "Règlement sur les chiens errants"
        m.get(f"{INSTITUTION_URL}/@search?portal_type=Publication", json=publications)
        modified(section)
        self.assertEqual(self.searchable_text_uids("chats"), set())
        self.assertEqual(self.searchable_text_uids("errants"), page_and_section)

        # no publication selected: the edit form stores None
        section.related_timestamped_publications = None
        modified(section)
        self.assertEqual(self.searchable_text_uids("errants"), set())

    @requests_mock.Mocker()
    def test_store_timestamped_publications_titles_when_iadeliberations_fails(self, m):
        set_iadeliberations_institution(m)
        publications = get_json("resources/json_iadeliberations_publications.json")
        m.get(f"{INSTITUTION_URL}/@search?portal_type=Publication", json=publications)
        section = self.add_timestamped_publications_section(publications)
        m.get(f"{INSTITUTION_URL}/@search?portal_type=Publication", status_code=500)
        modified(section)
        # the titles of the last answer stay searchable
        self.assertEqual(
            self.searchable_text_uids("chats"), {self.page.UID(), section.UID()}
        )
