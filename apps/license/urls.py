from django.urls import path

from apps.license.views.license_view import LicenseAdminView, AuthorizeView
from apps.license.views.organization_view import OrganizationAdminView


urlpatterns = [
    path('/app-auth', AuthorizeView.as_view(), name='app-auth'),
    # 管理后台接口
    path('/admin/organization', OrganizationAdminView.as_view(), name='organization'),
    path('/admin/license', LicenseAdminView.as_view(), name='license'),
]