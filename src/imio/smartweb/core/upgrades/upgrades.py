# -*- coding: utf-8 -*-

from imio.smartweb.core.browser.controlpanel import ISmartwebControlPanel
from imio.smartweb.core.contents import IPages
from imio.smartweb.core.contents.sections.base import ISection
from imio.smartweb.core.setuphandlers import CAMPAIGNVIEW_PORTAL_TYPE
from imio.smartweb.core.subscribers import store_timestamped_publications_titles
from imio.smartweb.core.utils import (
    populate_procedure_button_text as utils_populate_procedure_button_text,
)
from imio.smartweb.core.utils import reindex_searchable_text
from imio.smartweb.core.utils import taxonomy_fields
from imio.smartweb.locales import SmartwebMessageFactory as _
from Acquisition import aq_parent
from eea.facetednavigation.interfaces import ICriteria
from eea.facetednavigation.subtypes.interfaces import IFacetedNavigable
from plone import api
from plone.app.imagecropping import PAI_STORAGE_KEY
from plone.registry import field
from plone.registry import Record
from plone.registry.interfaces import IRegistry
from zope.annotation.interfaces import IAnnotations
from zope.component import getUtility
from zope.schema import getFieldNames

import logging

logger = logging.getLogger("imio.smartweb.core")
PROFILEID = "profile-imio.smartweb.core:default"


def configure_first_official_release(context):
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runImportStepFromProfile(PROFILEID, "plone.app.registry")
    portal_setup.runImportStepFromProfile(PROFILEID, "typeinfo")

    portal_setup.runImportStepFromProfile(PROFILEID, "catalog")
    portal_catalog = api.portal.get_tool("portal_catalog")
    # we could index only imio.smartweb.Page contents, but for some reason
    # api.content.find() doesn't find all objects
    portal_catalog.clearFindAndRebuild()
    logger.info("Reindexed catalog for category_and_topics index / metadata")


def set_thumb_scales(context):
    api.portal.set_registry_record("plone.thumb_scale_listing", "liste")
    api.portal.set_registry_record("plone.thumb_scale_summary", "vignette")


def update_actions(context):
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runImportStepFromProfile(PROFILEID, "actions")
    portal_actions = api.portal.get_tool("portal_actions")
    header_actions = getattr(portal_actions, "header_actions")
    if "e_guichet" in header_actions.objectIds():
        header_actions._delObject("e_guichet")
        logger.info("Deleted e_guichet header action")


def update_icons_and_names(context):
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runImportStepFromProfile(
        "profile-imio.smartweb.core:icons-basic", "plone.app.registry"
    )
    registry = getUtility(IRegistry)
    for old_icon in [
        "annuaire",
        "demarches",
        "ecoles",
        "horaires",
        "mobilite",
        "parkings",
        "sports",
        "tourisme",
        "travaux",
    ]:
        if f"smartweb.icon.{old_icon}" in registry:
            del registry.records[f"smartweb.icon.{old_icon}"]


def reload_registry(context):
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runImportStepFromProfile(PROFILEID, "plone.app.registry")


def reload_rolemap(context):
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runImportStepFromProfile(PROFILEID, "rolemap")


def reload_types(context):
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runImportStepFromProfile(PROFILEID, "typeinfo")


def reload_workflows(context):
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runImportStepFromProfile(PROFILEID, "workflow")


def check_itinerary_if_address_is_checked(context):
    brains = api.content.find(portal_type="imio.smartweb.SectionContact")
    for brain in brains:
        obj = brain.getObject()
        if "address" in obj.visible_blocks:
            if "itinerary" not in obj.visible_blocks:
                obj.visible_blocks.append("itinerary")
                obj._p_changed = 1


def add_placeholder_to_faceted_textsearch(context):
    brains = api.content.find(object_provides=IFacetedNavigable)
    for brain in brains:
        obj = brain.getObject()
        handler = ICriteria(obj)
        for criterion in handler.criteria:
            if criterion.widget == "text":
                criterion.placeholder = "Recherche"
                handler.criteria._p_changed = 1


def exclude_footers_from_parent_listing(context):
    brains = api.content.find(portal_type="imio.smartweb.Footer")
    for brain in brains:
        footer = brain.getObject()
        footer.exclude_from_parent_listing = True
        footer.reindexObject(idxs=["exclude_from_parent_listing"])


def reindex_all_pages(context):
    brains = api.content.find(object_provides=IPages)
    for brain in brains:
        try:
            obj = brain.getObject()
        except KeyError:
            logger.warn(f"getObject failed on {brain.getURL()}")
        else:
            obj.reindexObject()


def add_sendinblue_button_settings(context):
    fields = getFieldNames(ISmartwebControlPanel)
    fields.remove("sendinblue_button_position")
    fields.remove("sendinblue_button_text")
    registry = getUtility(IRegistry)
    registry.registerInterface(ISmartwebControlPanel, omit=fields, prefix="smartweb")


def add_svg_icon_preview_rows_setting(context):
    registry = getUtility(IRegistry)
    record_name = "smartweb.svg_icon_preview_rows"
    rows = []
    if record_name in registry.records:
        rows = registry.records[record_name].value or []
        del registry.records[record_name]

    fields = getFieldNames(ISmartwebControlPanel)
    fields.remove("svg_icon_preview_rows")
    registry.registerInterface(ISmartwebControlPanel, omit=fields, prefix="smartweb")
    registry[record_name] = [
        {
            "icon_name": row.get("icon_name", ""),
            "svg_file": row.get("svg_file", ""),
            "icon_preview": row.get("icon_preview", ""),
        }
        for row in rows
    ]


def find_multiple_categories_directory_views(context):
    brains = api.content.find(portal_type="imio.smartweb.DirectoryView")
    for brain in brains:
        directory = brain.getObject()
        if (
            directory.selected_categories is None
            or len(directory.selected_categories) <= 1
        ):
            continue
        msg = f"Found directory view with multiple categories : {directory.absolute_url()}"
        logger.warning(msg)
        api.portal.send_email(
            recipient="boulch@imio.be",
            subject="Multiple contacts categories in directory view",
            body=msg,
        )


def to_related_contacts(context):
    brains = api.content.find(portal_type="imio.smartweb.SectionContact")
    for brain in brains:
        obj = brain.getObject()
        if hasattr(obj, "related_contact"):
            setattr(obj, "related_contacts", [obj.related_contact])
            setattr(obj, "nb_contact_by_line", 1)
            delattr(obj, "related_contact")


def remove_deprecated_cropping_annotations(context):
    with api.env.adopt_user(username="admin"):
        brains = api.content.find(portal_type="imio.smartweb.Folder")
        for brain in brains:
            obj = brain.getObject()
            annotations = IAnnotations(obj)
            scales = annotations.get(PAI_STORAGE_KEY)
            if scales is not None and "banner_banner" in scales:
                del scales["banner_banner"]
                obj.reindexObject()
                logger.info(
                    f"Remove deprecated banner_banner cropping annotation on {obj.absolute_url()}"
                )


def migrate_is_in_portrait_mode(context):
    with api.env.adopt_user(username="admin"):
        brains = api.content.find(portal_type="imio.smartweb.SectionContact")
        for brain in brains:
            obj = brain.getObject()
            is_in_portrait_mode = getattr(obj, "is_in_portrait_mode", False)
            if is_in_portrait_mode:
                obj.orientation = "portrait"
                logger.info(
                    f"Migrated potrait mode to orientation portrait for {obj.absolute_url()}"
                )


def migrate_old_scales_from_vocabulary(context):
    with api.env.adopt_user(username="admin"):
        brains = api.content.find(
            portal_type=[
                "imio.smartweb.SectionContact",
                "imio.smartweb.SectionGallery",
            ]
        )
        for brain in brains:
            obj = brain.getObject()
            old_scale = obj.image_scale
            if old_scale in ["affiche", "vignette", "liste"]:
                continue
            new_scale = "affiche"
            if old_scale == "preview":
                new_scale = "vignette"
            obj.image_scale = new_scale
            logger.info(
                f"Migrated deprecated scale from {old_scale} to {new_scale} for {obj.absolute_url()}"
            )


def migrate_old_sizes_from_section_text(context):
    with api.env.adopt_user(username="admin"):
        brains = api.content.find(portal_type=["imio.smartweb.SectionText"])
        for brain in brains:
            obj = brain.getObject()
            old_scale = obj.image_size
            if old_scale in ["affiche", "vignette"]:
                continue
            new_scale = "affiche"
            if old_scale == "preview":
                new_scale = "vignette"
            obj.image_size = new_scale
            logger.info(
                f"Migrated deprecated scale from {old_scale} to {new_scale} for {obj.absolute_url()}"
            )


def migrate_section_default_width(context):
    with api.env.adopt_user(username="admin"):
        brains = api.content.find(object_provides=ISection.__identifier__)
        for brain in brains:
            obj = brain.getObject()
            if not obj.bootstrap_css_class:
                obj.bootstrap_css_class = "col-sm-12"
                logger.info(
                    f"Set default section width (col-sm-12) for {obj.absolute_url()}"
                )


def update_control_panel_combo_api_url(context):
    url_ts = ""
    try:
        url_ts = api.portal.get_registry_record("smartweb.url_formdefs_api") or ""
    except Exception:
        logger.info("La clé 'smartweb.url_formdefs_api' a été supprimée.")
        return
    url_ts = url_ts.replace("/api", "")
    url_ts = url_ts.replace("-formulaires", "")
    api.portal.set_registry_record("smartweb.url_formdefs_api", url_ts)


def update_control_panel_combo_api_fieldname(context):
    url_ts = ""
    try:
        url_ts = api.portal.get_registry_record("smartweb.url_formdefs_api") or ""
    except Exception:
        logger.info("La clé 'smartweb.url_formdefs_api' a été supprimée.")
    registry = getUtility(IRegistry)
    records = registry.records
    if "smartweb.url_ts" in records:
        return
    logger.info("Adding smartweb.url_ts to registry")  # noqa
    record = Record(
        field.TextLine(
            title=_("Url to e-guichet"),
            description=_("Exemple : https://COMMUNE.guichet-citoyen.be"),
            required=False,
        ),
        value=url_ts,
    )
    records["smartweb.url_ts"] = record

    record = Record(
        field.TextLine(
            title=_(
                "Username to consume e-guichet ideabox API (get Campaign, projects,...)"
            ),
            default="ideabox",
            required=False,
        )
    )
    records["smartweb.iaideabox_api_username"] = record

    record = Record(
        field.Password(
            title=_(
                "Password to consume e-guichet ideabox API (get Campaign, projects,...)"
            ),
            required=False,
        )
    )
    records["smartweb.iaideabox_api_password"] = record
    try:
        del registry.records["smartweb.url_formdefs_api"]
        logger.info("La clé 'smartweb.url_formdefs_api' a été supprimée.")
    except KeyError:
        logger.info("La clé 'smartweb.url_formdefs_api' n'existe pas dans le registre.")


def populate_procedure_button_text(context):
    utils_populate_procedure_button_text()


def remove_sendinblue_registry_records(context):
    registry = api.portal.get_tool("portal_registry")
    records_name = [
        "plone.icon.contenttype/imio-smartweb-sectionsendinblue",
        "smartweb.sendinblue_button_position",
        "smartweb.sendinblue_button_text",
    ]
    for record_name in records_name:
        if record_name in registry:
            del registry.records[record_name]


def uninstall_sendinblue(context):
    """Uninstall sendinblue."""
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runAllImportStepsFromProfile("profile-collective.sendinblue:uninstall")
    logger.info("Sendinblue uninstalled successfully.")


def add_sitemap_authentic_sources_registry(context):
    """(Re)create the smartweb.sitemap_authentic_sources control-panel record.

    The field type changed from a ``List(Choice)`` multiselect to a
    ``List(DictRow)`` DataGridField. On a dev instance where an earlier run of
    this step created the old-typed record, we delete it first to avoid a
    persistent field-type conflict, then re-import the registry so the current
    DataGridField is registered with its default rows (enabled / max items).
    """
    registry = api.portal.get_tool("portal_registry")
    if "smartweb.sitemap_authentic_sources" in registry:
        del registry.records["smartweb.sitemap_authentic_sources"]
        logger.info("Removed obsolete smartweb.sitemap_authentic_sources record.")
    portal_setup = api.portal.get_tool("portal_setup")
    portal_setup.runImportStepFromProfile(PROFILEID, "plone.app.registry")
    logger.info("smartweb.sitemap_authentic_sources registry record ensured.")


def add_campaignview_to_displayed_types(context):
    """Let CampaignView show up in the navigation menu on ideabox sites.

    The ideabox profile creates the FTI and allows it inside a Folder, but
    navigation tabs are filtered on plone.displayed_types, from which the type
    was missing. Sites without ideabox are left alone: the setting is validated
    against the existing portal_types.
    """
    portal_types = api.portal.get_tool("portal_types")
    if CAMPAIGNVIEW_PORTAL_TYPE not in portal_types:
        logger.info(f"Ideabox is not installed, {CAMPAIGNVIEW_PORTAL_TYPE} not shown")
        return
    displayed_types = api.portal.get_registry_record("plone.displayed_types")
    if CAMPAIGNVIEW_PORTAL_TYPE in displayed_types:
        return
    api.portal.set_registry_record(
        "plone.displayed_types",
        tuple(displayed_types) + (CAMPAIGNVIEW_PORTAL_TYPE,),
    )
    logger.info(f"Added {CAMPAIGNVIEW_PORTAL_TYPE} to plone.displayed_types")


def index_taxonomy_labels(context):
    """Add the labels of taxonomy terms to SearchableText of existing objects"""
    catalog = api.portal.get_tool("portal_catalog")
    for field_name, _utility in taxonomy_fields():
        if field_name not in catalog.indexes():
            continue
        identifiers = catalog.uniqueValuesFor(field_name)
        if identifiers:
            reindex_searchable_text(field_name, identifiers)


def exclude_timestamped_publications_from_search(context):
    """Find the page of a timestamped publication, not its section, as for the
    other sections"""
    portal_type = "imio.smartweb.SectionTimestampedPublications"
    types_not_searched = api.portal.get_registry_record("plone.types_not_searched")
    if portal_type in types_not_searched:
        return
    api.portal.set_registry_record(
        "plone.types_not_searched", tuple(types_not_searched) + (portal_type,)
    )
    logger.info(f"Added {portal_type} to plone.types_not_searched")


def index_timestamped_publications_titles(context):
    """Add the titles of timestamped publications to SearchableText of their
    sections and pages"""
    brains = api.content.find(
        portal_type="imio.smartweb.SectionTimestampedPublications"
    )
    failures = 0
    for brain in brains:
        section = brain.getObject()
        if not store_timestamped_publications_titles(section):
            failures += 1
            logger.warning(
                f"iA.Delib did not answer: publications titles of "
                f"{section.absolute_url()} are not indexed"
            )
            continue
        section.reindexObject(idxs=["SearchableText"])
        aq_parent(section).reindexObject(idxs=["SearchableText"])
    logger.info(f"Indexed publications titles of {len(brains) - failures} sections")
    if failures:
        # Viewing their pages does not repair them: the view stores the titles
        # again only when the publications change in iA.Delib
        logger.warning(
            f"iA.Delib did not answer for {failures} sections: run this upgrade "
            f"step again to index their publications titles"
        )
