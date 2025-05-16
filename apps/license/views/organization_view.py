from django.http import HttpRequest
from django.views import View

from apps.license.models import Organization
from libs.boost.http import JsonResponse, paginate_data
from libs.boost.parser import Argument, JsonParser
from utils.decorators import admin_required
from utils.utils import generate_random_str
from django.utils import timezone

__FILED_EXISTS__ = '已存在'

class OrganizationAdminView(View):
    @admin_required
    def get(self, request:HttpRequest) -> JsonResponse:
        param, error = JsonParser(
            Argument('current', data_type=int, required=False),
            Argument('page_size', data_type=int, required=False),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
         # 获取所有的版本信息
        organizations = Organization.objects.all()
    
        page_data = paginate_data(organizations, 
                                  current=param.current if param.current != None else 1, 
                                  page_size=param.page_size if param.page_size != None else 10, 
                                  item_handler=lambda organization:
                                  {
                                    'id':organization.id, 
                                    'name':organization.name, 
                                    'code':organization.code, 
                                  } )
        return JsonResponse(page_data)
    
    @admin_required
    def post(self, request:HttpRequest)-> JsonResponse:
        param, error = JsonParser(
            Argument('name', data_type=str, required=True),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        if Organization.objects.filter(name=param.name).exists() :
            return JsonResponse(error_message=f"企业名称{__FILED_EXISTS__}")
        code = None
        while code is None or Organization.objects.filter(code=code).exists():
            code = generate_random_str(6,False).upper()
        organization = Organization.objects.create(
            name = param.name,
            code = code,
            created_user = request.account
        )
        return JsonResponse(organization.to_dict(selects=['id','name','code']))
    
    @admin_required
    def patch(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: Organization.objects.filter(id=id).exists()),
            Argument('name', data_type=str, required=False),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        if Organization.objects.filter(name=param.name).exclude(id=param.id).exists() :
            return JsonResponse(error_message=f"企业名称{__FILED_EXISTS__}")
        Organization.objects.filter(id=param.id).update(name=param.name, updated_user=request.account)
        return JsonResponse()
    
    @admin_required
    def delete(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: Organization.objects.filter(id=id).exists()),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        Organization.objects.filter(id=param.id).update(deleted_at=timezone.now(), updated_user=request.account)
        return JsonResponse()
        