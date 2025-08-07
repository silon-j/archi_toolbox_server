
#插件版本信息
from django.http import HttpRequest, JsonResponse
from django.views import View
import loguru

from apps.plugin.models import Developer, Plugin, PluginCategory, PluginVersion
from apps.plugin.views.plugin_views import __FILED_EXISTS__, __FILED_NOT_EXISTS__, __FILED_REQUIRED__, __VERSION_DELETE_REQUIRE_ERR__
from libs.boost.http import HttpStatus, paginate_data
from libs.boost.parser import Argument, JsonParser
from utils.decorators import admin_required
from django.db import transaction
from django.db.models import Q, Count, Max
from django.utils import timezone

class PluginVersionView(View):
    ORDER_USE='use_count'
    ORDER_CREATE='recent_create'
    ORDER_UPDATE='recent_update'
    ORDER_CHOICES = (
        (ORDER_USE, '下载量'),
        (ORDER_CREATE, '最近创建'),
        (ORDER_UPDATE, '最近更新'),
    )
    #获取插件列表
    def get(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('filter', data_type=str, required=False),
            Argument('category_id', data_type=int, required=False),
            # , filter_func=lambda order_type: [PluginVersionView.ORDER_USE, PluginVersionView.ORDER_CREATE, PluginVersionView.ORDER_UPDATE].__contains__(order_type)
            Argument('order', data_type=str, required=False)
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        param.ids = request.GET.getlist('ids')
        if (param.category_id is None and param.filter is None) and (param.ids is None or len(param.ids) == 0):
            return JsonResponse(error_message=f"分类ID{__FILED_REQUIRED__}")
        # 从所有插件开始
        plugin_ids = Plugin.objects.all().values('id')
        #如果直接查询插件版本列表，使用特殊逻辑返回数据
        if param.ids and len(param.ids) > 0:
            try:
                [int(id) for id in param.ids]
            except:
                return JsonResponse(error_message=f"存在非法或已被删除的插件版本Id")
            plugin_versions = PluginVersion.objects.filter(id__in=param.ids)
            # if len(plugin_versions) != len(param.ids):
            #     return JsonResponse(error_message=f"存在非法或已被删除的插件版本Id")
            result = []
            for item in plugin_versions:
                tags = [tag.text for tag in item.plugin.tags.all()]
                result.append({'id':item.plugin.id, 'version_id':item.id, 'version_no':item.version_no, 'name':item.plugin.name, 'icon_url':item.plugin.icon_url, 'attachment_url':item.attachment_url, 'attachment_size':item.attachment_size, 'execution_file_path':item.execution_file_path,'type':item.plugin.type,'link':item.plugin.link,'tags': tags })
            return JsonResponse(result)
        category_ids = None
        if param.category_id:
            if not PluginCategory.objects.filter(id=param.category_id).exists():
                return JsonResponse(error_message=f"分类id{__FILED_NOT_EXISTS__}")
            category_ids_query = PluginCategory.objects.filter(parent__id=param.category_id).values('id')
            category_ids = [item['id'] for item in category_ids_query]
            plugin_ids = plugin_ids.filter(categories__id__in=category_ids)
        if param.filter and len(param.filter) > 0:
            # 插件名称, 插件描述 ,更新描述, 标签 包含搜索内容
            plugin_ids = plugin_ids.filter(Q(name__icontains=param.filter)|Q(description__icontains=param.filter)|Q(tags__text__icontains=param.filter)|Q(versions__description__icontains=param.filter)).values('id')
        plugins = Plugin.objects.all().filter(id__in=plugin_ids)
        if param.order:
            if [PluginVersionView.ORDER_USE, PluginVersionView.ORDER_CREATE, PluginVersionView.ORDER_UPDATE].__contains__(param.order) == False:
                param.order = PluginVersionView.ORDER_USE
            match param.order:
                case PluginVersionView.ORDER_USE:
                    plugins = plugins.annotate(log_count=Count('versions__logs')).order_by('log_count')  
                case PluginVersionView.ORDER_CREATE:
                    plugins = plugins.order_by('-created_at')
                case PluginVersionView.ORDER_UPDATE:
                    plugins = plugins.annotate(newest_version_id=Max('versions__id')).order_by('-newest_version_id')            
        #怎么获取最新的插件版本 item.versions.first() 这里要特殊处理下
        result = []
        for item in plugins:
            newest_version = item.versions.order_by('-id').first()
            tags = [tag.text for tag in item.tags.all()]
            if param.category_id:
                for category in item.categories.filter(id__in=category_ids) if category_ids != None else item.categories.all():
                    result.append({'id':item.id, 'version_id':newest_version.id, 'version_no':newest_version.version_no, 'name':item.name, 'icon_url':item.icon_url, 'attachment_url':newest_version.attachment_url, 'attachment_size':newest_version.attachment_size, 'execution_file_path':newest_version.execution_file_path,'type':item.type, 'link':item.link,'category':category.name, 'category_id':category.id,'tags': tags })
            else:
                result.append({'id':item.id, 'version_id':newest_version.id, 'version_no':newest_version.version_no, 'name':item.name, 'icon_url':item.icon_url, 'attachment_url':newest_version.attachment_url, 'attachment_size':newest_version.attachment_size, 'execution_file_path':newest_version.execution_file_path,'type':item.type, 'link':item.link, 'tags': tags })

        return JsonResponse(result)
    
    '''
    发布新版本信息
    '''
    @admin_required
    def post(self, request:HttpRequest):
        version, error = JsonParser(
            Argument('app_id',  data_type=int, required=True, filter_func=lambda id: Plugin.objects.filter(id=id).exists()),
            Argument('version_no', data_type=str, required=True),
            Argument('description', data_type=str, required=True),
            Argument('attachment_url', data_type=str, required=True, help=f"请确认文件上传完成或填写文件链接"),
            Argument('attachment_size', data_type=int, required=False, nullable=True),
            Argument('execution_file_path', data_type=str, required=False),
            Argument('authors', data_type=list, required=False),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        plugin = Plugin.objects.filter(id=version.app_id).first()
        if plugin.type == Plugin.TYPE_APPLICATION and version.execution_file_path is None :
            return JsonResponse(error_message=f"应用入口{__FILED_REQUIRED__}")
        if PluginVersion.objects.filter(Q(plugin__id=version.app_id)&Q(version_no=version.version_no)).exists() :
            return JsonResponse(error_message=f"插件版本号{__FILED_EXISTS__}")
        pluginVersionObj = None
        with transaction.atomic():
            savepoint_id = transaction.savepoint()
            try:
                developers = []
                for developer in version.authors:
                    if developer.get('name','') == '':
                        return JsonResponse(error_message=f"开发者名字{__FILED_REQUIRED__}")
                    developer, created = Developer.objects.get_or_create(name=developer.get('name'),phone=developer.get('phone', ''),email=developer.get('email','')) 
                    developers.append(developer)
                pluginVersionObj = PluginVersion.objects.create(
                    plugin=plugin,
                    version_no=version.version_no,
                    description=version.description,
                    attachment_url=version.attachment_url,
                    attachment_size=version.attachment_size,
                    execution_file_path=version.execution_file_path,
                    created_user=request.account
                )
                pluginVersionObj.authors.set(developers)
            except Exception as e:
                transaction.savepoint_rollback(savepoint_id)
                # 事务继续，但是撤销到了savepoint_id指定的状态
                loguru.logger.error(f"创建失败: {e}")
                return JsonResponse(error_message=e)
        return JsonResponse(pluginVersionObj.id)
    
    @admin_required
    def patch(self, request:HttpRequest):
        version, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: PluginVersion.objects.filter(id=id).exists()),
            Argument('version_no', data_type=str, required=True),
            Argument('description', data_type=str, required=True),
            Argument('developers', data_type=list, required=False),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        # if Plugin.objects.filter(name=plugin.name).exclude(id=plugin.id).exists() :
        #     return JsonResponse(error_message=f"插件名称{__FILED_EXISTS__}")
        with transaction.atomic():
            savepoint_id = transaction.savepoint()
            try:
                pluginVersionObj = PluginVersion.objects.filter(id=version.id).first()
                pluginVersionObj.description = version.description
                pluginVersionObj.version_no = version.version_no

                if version.developers is not None:
                    developers = []
                    for developer in version.developers:
                        if developer.get('name','') == '':
                            transaction.savepoint_rollback(savepoint_id)
                            return JsonResponse(error_message=f"开发者名字{__FILED_REQUIRED__}")
                        developer, created = Developer.objects.get_or_create(name=developer.get('name'),phone=developer.get('phone', ''),email=developer.get('email','')) 
                        developers.append(developer)
                    pluginVersionObj.authors.set(developers)
                pluginVersionObj.save()
                return JsonResponse(status_code=HttpStatus.HTTP_200_OK)
    
            except Exception as e:
                transaction.savepoint_rollback(savepoint_id)
                # 事务继续，但是撤销到了savepoint_id指定的状态
                loguru.logger.error(f"更新失败: {e}")
                return JsonResponse(error_message=e)


    @admin_required
    def delete(self, request:HttpRequest):
        plugin_version, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: PluginVersion.objects.filter(id=id).exists()),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        obj:PluginVersion = PluginVersion.objects.filter(id=plugin_version.id).first()

        if obj.deleted_at is not None:
            return JsonResponse(status_code=HttpStatus.HTTP_204_NO_CONTENT)
        if PluginVersion.objects.filter(plugin__id=obj.plugin_id).count() == 1:
            return JsonResponse(error_message=__VERSION_DELETE_REQUIRE_ERR__)
        obj.deleted_at = timezone.now()
        obj.deleted_user = request.account
        obj.save()
        return JsonResponse(status_code=HttpStatus.HTTP_200_OK)
        
#插件版本信息
class PluginVersionListView(View):
    @admin_required
    def get(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('current', data_type=int, required=False),
            Argument('page_size', data_type=int, required=False),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        # 从所有插件开始
        pluginVersions = PluginVersion.objects.all()
        page_data = paginate_data(pluginVersions, 
                                  current=param.current if param.current != None else 1, 
                                  page_size=param.page_size if param.page_size != None else 10, 
                                  item_handler=lambda pluginVersion:
                                    {
                                    'id':pluginVersion.id, 
                                    'plugin_id':pluginVersion.plugin.id, 
                                    'plugin_name':pluginVersion.plugin.name, 
                                    'version_no': pluginVersion.version_no, 
                                    'description':pluginVersion.description,
                                    'publish_date':pluginVersion.publish_date,
                                    'developers': [{'id': author.id, 'name': author.name, 'email': author.email, 'phone': author.phone} for author in pluginVersion.authors.all()],
                                    'use_count': pluginVersion.logs.count()
                                    })
        return JsonResponse(page_data)

#插件详情接口
class PluginVersionDetailView(View):
    def get(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('version_id', data_type=int, required=True, help=f'插件版本ID{__FILED_REQUIRED__}', filter_func=lambda id: PluginVersion.objects.filter(id=id).exists()),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        pluginVersionObj = PluginVersion.objects.filter(id=param.version_id).first()
        # 将模型实例序列化为字典或其他格式
        plugin_dto = {
            'id': pluginVersionObj.id,
            'plugin_id': pluginVersionObj.plugin.id,
            'user_manual': pluginVersionObj.plugin.user_manual,
            'icon_url': pluginVersionObj.plugin.icon_url,
            'plugin_type': pluginVersionObj.plugin.type,
            'version_no': pluginVersionObj.version_no,
            'versions':[{ 'id': item.id, 'version_no': item.version_no } for item in pluginVersionObj.plugin.versions.all()],
            'name': pluginVersionObj.plugin.name, 
            'is_external': pluginVersionObj.plugin.is_external, 
            'description':pluginVersionObj.plugin.description,
            'update_description':pluginVersionObj.description,
            'link':pluginVersionObj.plugin.link,
            'update_description':pluginVersionObj.description,
            'attachment_url':pluginVersionObj.attachment_url,
            'attachment_size':pluginVersionObj.attachment_size,
            'execution_file_path':pluginVersionObj.execution_file_path,
            'publish_date':pluginVersionObj.publish_date,
            'tags':[item.text for item in pluginVersionObj.plugin.tags.all()],
            'authors':[{'name':item.name, 'phone':item.phone,'email':item.email} for item in pluginVersionObj.authors.all()],
        }
        # 返回JSON响应
        return JsonResponse(plugin_dto)