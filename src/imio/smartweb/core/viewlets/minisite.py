# -*- coding: utf-8 -*-

from imio.smartweb.core.behaviors.minisite import IImioSmartwebMinisite
from plone import api
from plone.app.layout.viewlets import common
from urllib.parse import urlparse


def get_hostname(context):
    """Domain shown in the "Go to ..." link of a minisite (without "www.")."""
    root_url = api.portal.get_navigation_root(context).absolute_url()
    domain = urlparse(root_url).netloc
    if domain.startswith("www."):
        domain = domain[4:]
    return domain


class MinisitePortalLinkViewlet(common.ViewletBase):
    """ """

    def get_hostname(self):
        return get_hostname(self.context)

    def available(self):
        root = api.portal.get_navigation_root(self.context)
        return IImioSmartwebMinisite.providedBy(root)
