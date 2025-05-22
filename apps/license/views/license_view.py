from datetime import datetime
from django.http import HttpRequest
from django.views import View
from django.db import transaction
from loguru import logger

from apps.license.models import License, LicensePlugin, Organization
from apps.plugin.models import Plugin
from libs.boost.http import JsonResponse, paginate_data
from libs.boost.parser import Argument, JsonParser
from utils.decorators import admin_required
from utils.utils import generate_random_str
from django.utils import timezone

__FILED_EXISTS__ = '已存在'
def date_greater_now(date_str: str) -> bool:
    return date_greater_than(date_str, timezone.now().strftime("%Y-%m-%d"))
    
def date_greater_than(date_str: str, date_str2:str) -> bool:
    date = convert_datetime(date_str)
    date2 = convert_datetime(date_str2)
    if date is None or date2 is None:
        return False
    return date >= date2
   
def convert_datetime(date_str: str) -> datetime | None:
    try:
        date_str = date_str.replace("T", " ")
        return datetime.strptime(date_str,"%Y-%m-%d %H:%M:%S").date()
    except:
        try:
            return datetime.strptime(date_str,"%Y-%m-%d").date()
        except:
            return None    
        
class LicenseAdminView(View):
    @admin_required
    def get(self, request:HttpRequest) -> JsonResponse:
        param, error = JsonParser(
            Argument('current', data_type=int, required=False),
            Argument('page_size', data_type=int, required=False),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
         # 获取所有的版本信息
        licenses = License.objects.all().select_related('created_user')
    
        page_data = paginate_data(licenses, 
                                  current=param.current if param.current != None else 1, 
                                  page_size=param.page_size if param.page_size != None else 10, 
                                  item_handler=lambda license: license.to_dto())
        return JsonResponse(page_data)
    
    @admin_required
    def post(self, request:HttpRequest)-> JsonResponse:
        param, error = JsonParser(
            Argument('apps', data_type=list, required=True),
            Argument('start_at', data_type=str, required=True, filter_func=lambda expired: date_greater_now(expired)),
            Argument('expired_at', data_type=str, required=True, filter_func=lambda expired: date_greater_now(expired)),
            Argument('server_info', data_type=str, required=False),
            Argument('organization_id', data_type=int, required=False, filter_func=lambda id: Organization.objects.filter(id=id).exists()),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        if date_greater_than(param.start_at, param.expired_at):
            return JsonResponse(error_message='授权开始时间必须小于授权结束时间')

        code = None
        while code is None or  License.objects.filter(key=code).exists() :
            code = f'{generate_random_str(4,False)}-{generate_random_str(4,False)}-{generate_random_str(4,False)}-{generate_random_str(4,False)}'.upper()
       
        with transaction.atomic():
            savepoint_id = transaction.savepoint()
            try:
                license = License.objects.create(
                    key = code,
                    start_at = convert_datetime(param.start_at),
                    expired_at = convert_datetime(param.expired_at),
                    server_info = param.server_info,
                    created_user = request.account,
                    organization_id = param.organization_id
                )
                if param.apps is not None:
                    for app in param.apps:
                        app_id = int(app.get('id', 0))
                        if app_id > 0 and Plugin.objects.filter(id=app_id).filter(is_external=False).exists():
                            LicensePlugin.objects.create(license=license,plugin_id=app_id) 
                        else:
                            transaction.savepoint_rollback(savepoint_id)
                            return JsonResponse(error_message=f"不存在的自研插件id-{app}")
                return JsonResponse(license.to_dto())
            except Exception as e:
                transaction.savepoint_rollback(savepoint_id)
                # 事务继续，但是撤销到了savepoint_id指定的状态
                logger.error(f"生成授权码失败: {e}")
                return JsonResponse(error_message=e)

    @admin_required
    def patch(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: License.objects.filter(id=id).exists()),
            Argument('is_active', data_type=bool, required=False),
            Argument('start_at', data_type=str, required=False, filter_func=lambda expired: date_greater_now(expired)),
            Argument('expired_at', data_type=str, required=False, filter_func=lambda expired:date_greater_now(expired)),
            Argument('server_info', data_type=str, required=False),
            Argument('apps', data_type=list, required=False),
            Argument('organization_id', data_type=int, required=False, filter_func=lambda id: Organization.objects.filter(id=id).exists()),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
       
        with transaction.atomic():
            savepoint_id = transaction.savepoint()
            try:
                license = License.objects.get(id=param.id)
                if param.is_active is not None:
                    license.is_active = param.is_active
                if param.start_at is not None:
                    license.start_at = convert_datetime(param.start_at)
                if param.expired_at is not None:
                    license.expired_at = convert_datetime(param.expired_at)
                if param.server_info is not None:
                    license.server_info = param.server_info
                if param.organization_id is not None:
                    license.organization_id = param.organization_id
                if license.expired_at < license.start_at:
                    return JsonResponse(error_message='授权开始时间必须小于授权结束时间')
                license.updated_user = request.account
                license.save()
                if param.apps is not None:
                    LicensePlugin.objects.filter(license=license).delete()
                    for app in param.apps:
                        app_id = int(app.get('id', 0))
                        if app_id > 0 and Plugin.objects.filter(id=app_id).filter(is_external=False).exists():
                            LicensePlugin.objects.create(license=license,plugin_id=app_id) 
                        else:
                            transaction.savepoint_rollback(savepoint_id)
                            return JsonResponse(error_message=f"不存在的自研插件id-{app}")
                return JsonResponse(license.to_dto())
            except Exception as e:
                transaction.savepoint_rollback(savepoint_id)
                # 事务继续，但是撤销到了savepoint_id指定的状态
                logger.error(f"更新授权码失败: {e}")
                return JsonResponse(error_message=e)
    
    @admin_required
    def delete(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: License.objects.filter(id=id).exists()),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        License.objects.filter(id=param.id).update(deleted_at=timezone.now(), updated_user=request.account)
        return JsonResponse()

class AuthorizeView(View):
    def post(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('license', data_type=str, required=True),
            Argument('app_code', data_type=str, required=True),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        records = LicensePlugin.objects.filter(license__key=param.license,plugin__code=param.app_code)
        if not records.exists():
            return JsonResponse(error_message=f"授权码不存在")
        license = records.filter(
            license__is_active=True,
            license__start_at__lte=timezone.now().date(),
            license__expired_at__gte=timezone.now().date()
        ).first()
        if not license:
            return JsonResponse(error_message=f"授权码已过期")
        return JsonResponse({'is_active':True, 'expired_time':license.license.expired_at.date()})