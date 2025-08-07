from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.views import View
from django.db import transaction, models
from django.db.models import Count
from django.utils import timezone
import loguru

from apps.plugin.models import Developer, OperationLog, Plugin, PluginCategory, PluginVersion, Tag
from libs.boost.parser import Argument, JsonParser
from libs.boost.http import HttpStatus, JsonResponse, paginate_data
import os
from sts.sts import Sts
from utils.decorators import admin_required

__FILED_REQUIRED__ : str = "不可以为空"
__FILED_EXISTS__ : str = "已存在"
__FILED_NOT_EXISTS__ : str = "不可用"
__COS_CREDENTIAL_ERR__ : str = "获取腾讯云对象存储令牌出现错误"
__VERSION_DELETE_REQUIRE_ERR__ : str = "无法删除插件最后一个版本"
# Create your views here.
class CosTempCredentialView(View):
    def get(self, request:HttpRequest):
        config = {
            'url': 'https://sts.tencentcloudapi.com/',
            # 临时密钥有效时长，单位是秒
            'duration_seconds': 1800,
            'secret_id': os.environ['COS_SECRET_ID'],
            # 固定密钥
            'secret_key': os.environ['COS_SECRET_KEY'],
            # 换成你的 bucket
            'bucket': 'toolbox-1332569462',
            # 换成 bucket 所在地区
            'region': 'ap-shanghai',
            # 这里改成允许的路径前缀，可以根据自己网站的用户登录态判断允许上传的具体路径
            # 例子： a.jpg 或者 a/* 或者 * (使用通配符*存在重大安全风险, 请谨慎评估使用)
            'allow_prefix': ['app_store/attachments/*','app_store/icons/*'],
            'resource': [
                "qcs::cos:ap-shanghai:toolbox-1332569462/app_store/*"
            ],
            # 密钥的权限列表。简单上传和分片需要以下的权限，其他权限列表请看 https://cloud.tencent.com/document/product/436/31923
            'allow_actions': [
                # 简单上传
                'name/cos:PutObject',
                'name/cos:PostObject',
                "name/cos:InitiateMultipartUpload", 
                "name/cos:ListMultipartUploads", 
                "name/cos:ListParts",
                "name/cos:UploadPart",
                "name/cos:CompleteMultipartUpload",
                "name/cos:HeadObject",
                "name/cos:GetObject"
            ],

            # 临时密钥生效条件，关于condition的详细设置规则和COS支持的condition类型可以参考 https://cloud.tencent.com/document/product/436/71306
        }

        try:
            sts = Sts(config)
            response = sts.get_credential()
            return JsonResponse(response)
        except Exception as e:
            loguru.logger.error(e)
            return JsonResponse(error_message=__COS_CREDENTIAL_ERR__)
    
#插件信息
class PluginView(View):
    '''
        创建插件信息,新建插件必然带一个版本信息
    '''
    def post(self, request:HttpRequest):
        plugin, error = JsonParser(
            Argument('name', data_type=str, required=True),
            Argument('icon_url', data_type=str, required=True),
            Argument('category_ids', data_type=list, required=True),
            Argument('version_no', data_type=str, required=True),
            Argument('description', data_type=str, required=True),
            Argument('code', data_type=str, required=False),
            Argument('link', data_type=str, required=False),
            Argument('type', data_type=int, required=True, filter_func=lambda type: [Plugin.TYPE_PLUGIN, Plugin.TYPE_LINK, Plugin.TYPE_APPLICATION].__contains__(type)),
            Argument('attachment_url', data_type=str, required=True, help=f"请确认文件上传完成或填写文件链接"),
            Argument('attachment_size', data_type=int, required=False, nullable=True),
            Argument('is_external', data_type=bool, required=False),
            Argument('execution_file_path', data_type=str, required=False),
            Argument('authors', data_type=list, required=False),
            Argument('tags', data_type=list, required=False),
            Argument('user_manual', data_type=str, required=False),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        if plugin.type == Plugin.TYPE_APPLICATION and plugin.execution_file_path is None :
            return JsonResponse(error_message=f"应用入口{__FILED_REQUIRED__}")
        if Plugin.objects.filter(name=plugin.name).exists() :
            return JsonResponse(error_message=f"插件名称{__FILED_EXISTS__}")
        pluginObj = None
        with transaction.atomic():
            savepoint_id = transaction.savepoint()
            try:
                categories = PluginCategory.objects.filter(id__in=plugin.category_ids)
                pluginObj = Plugin.objects.create(
                    name=plugin.name,
                    icon_url=plugin.icon_url,
                    link=plugin.link,
                    code=plugin.code,
                    type=plugin.type,
                    description=plugin.description,
                    is_external=plugin.is_external if plugin.is_external is not None else False,
                    created_user=request.account,
                    user_manual=plugin.user_manual
                )
                pluginObj.categories.set(categories)
                tags = []
                for tag_text in plugin.tags:
                    tag, created = Tag.objects.get_or_create(text=tag_text)  # 假设Tag模型有一个name字段
                    tags.append(tag)
                pluginObj.tags.set(tags)
                developers = []
                for developer in plugin.authors:
                    if developer.get('name','') == '':
                        return JsonResponse(error_message=f"开发者名字{__FILED_REQUIRED__}")
                    developer, created = Developer.objects.get_or_create(name=developer.get('name'),phone=developer.get('phone', ''),email=developer.get('email','')) 
                    developers.append(developer)
                pluginVersionObj = PluginVersion.objects.create(
                    plugin=pluginObj,
                    version_no=plugin.version_no,
                    description='',
                    attachment_url=plugin.attachment_url,
                    attachment_size=plugin.attachment_size,
                    execution_file_path=plugin.execution_file_path,
                    created_user=request.account
                )
                pluginVersionObj.authors.set(developers)
            except Exception as e:
                transaction.savepoint_rollback(savepoint_id)
                # 事务继续，但是撤销到了savepoint_id指定的状态
                loguru.logger.error(f"创建失败: {e}")
                return JsonResponse(error_message=e)
        return JsonResponse(pluginObj.id)
    @admin_required
    def patch(self, request:HttpRequest):
        plugin, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: Plugin.objects.filter(id=id).exists()),
            Argument('name', data_type=str, required=False),
            Argument('code', data_type=str, required=False, nullable=True),
            Argument('description', data_type=str, required=False),
            Argument('icon_url', data_type=str, required=False),
            Argument('category_ids', data_type=list, required=False),
            Argument('is_external', data_type=bool, required=False),
            Argument('user_manual', data_type=str, required=False)
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        if Plugin.objects.filter(name=plugin.name).exclude(id=plugin.id).exists() :
            return JsonResponse(error_message=f"插件名称{__FILED_EXISTS__}")
        plugin_obj = Plugin.objects.filter(id=plugin.id).first()
        if plugin.name:
            plugin_obj.name = plugin.name
        if plugin.code:
            plugin_obj.code = plugin.code
        if plugin.icon_url:
            plugin_obj.icon_url = plugin.icon_url
        if plugin.category_ids is not None:
            categories = PluginCategory.objects.filter(id__in=plugin.category_ids)
            if categories.count() < len(plugin.category_ids):
                return JsonResponse(error_message=f"存在非法的插件分类Id")
            plugin_obj.categories.set(categories)
        if plugin.description is not None:
            plugin_obj.description = plugin.description
        if plugin.is_external is not None:
            # TODO 
            plugin_obj.is_external = plugin.is_external
        if plugin.user_manual and plugin.user_manual != '':
            plugin_obj.user_manual = plugin.user_manual
        plugin_obj.updated_user = request.account
        plugin_obj.save()
        return JsonResponse()
    
    @admin_required
    def delete(self, request:HttpRequest):
        plugin, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: Plugin.objects.filter(id=id).exists()),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        with transaction.atomic():
            savepoint_id = transaction.savepoint()
            try:
                # 先将子类标志为删除
                children:PluginVersion = PluginVersion.objects.filter(plugin_id=plugin.id)
                for child in children:
                    child.deleted_at = timezone.now()
                    child.deleted_user = request.account
                    child.save()
                obj:Plugin = Plugin.objects.filter(id=plugin.id).first()
                if obj.deleted_at is not None:
                    return JsonResponse(status_code=HttpStatus.HTTP_204_NO_CONTENT)
                obj.deleted_at = timezone.now()
                obj.deleted_user = request.account
                obj.save()
                return JsonResponse(status_code=HttpStatus.HTTP_200_OK)
       
            except Exception as e:
                transaction.savepoint_rollback(savepoint_id)
                # 事务继续，但是撤销到了savepoint_id指定的状态
                loguru.logger.error(f"删除失败: {e}")
                return JsonResponse(error_message=e)
    #获取插件详情
    def get(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('id', data_type=int, required=True, help=f'插件ID{__FILED_REQUIRED__}', filter_func=lambda id: Plugin.objects.filter(id=id).exists()),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        pluginObj = Plugin.objects.filter(id=param.id).first()
        # 将模型实例序列化为字典或其他格式
        plugin_dto = pluginObj.to_dto()
        # 返回JSON响应
        return JsonResponse(plugin_dto)
#插件信息
class PluginListView(View):
    @admin_required
    def get(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('current', data_type=int, required=False),
            Argument('page_size', data_type=int, required=False),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)

        plugins = Plugin.objects.all()
        page_data = paginate_data(plugins, 
                                  current=param.current if param.current != None else 1, 
                                  page_size=param.page_size if param.page_size != None else 10, 
                                  item_handler=lambda plugin:
                                    {
                                    'id':plugin.id, 
                                    'icon_url':plugin.icon_url, 
                                    'name': plugin.name, 
                                    'code': plugin.code, 
                                    'description': plugin.description, 
                                    'categories': [{'id':category.id, 'name':category.name, 'parent_name':category.parent.name if category.parent != None else None } for category in plugin.categories.all()],
                                    'type':plugin.type,
                                    'is_external':plugin.is_external,
                                    'link':plugin.link,
                                    'version_count':plugin.versions.count(),
                                    'use_count': plugin.versions.annotate(log_count=Count('logs')).aggregate(use_count=models.Sum('log_count'))['use_count'],
                                    'user_manual':plugin.user_manual
                                    })
        return JsonResponse(page_data)

#获取我的已发布插件信息
class PluginPublishListView(View):
    @admin_required
    def get(self, request:HttpRequest):
        plugins = Plugin.objects.filter(created_user__id=request.account.id)
        result = []
        for item in plugins:
            newest_version = item.versions.order_by('-id').first()
            tags = [tag.text for tag in item.tags.all()]
            result.append({'id':item.id, 'version_id':newest_version.id, 'version_no':newest_version.version_no, 'name':item.name, 'icon_url':item.icon_url, 'attachment_url':newest_version.attachment_url, 'attachment_size':newest_version.attachment_size, 'execution_file_path':newest_version.execution_file_path,'type':item.type,'link':item.link, 'tags': tags })
        return JsonResponse(result)

#插件分类信息接口
class PluginCategoryView(View):
    def get(self, request:HttpRequest):
        try:
            categories = list(PluginCategory.objects.filter(parent=None))
            categorized_data = self._build_category_tree(categories)
            return JsonResponse(categorized_data)
        except Exception as e:
            loguru.logger.error(f"生成插件类别失败: {e}")
            return JsonResponse(error_message='获取插件分类失败')
    @admin_required
    def post(self, request:HttpRequest):
        form, error = JsonParser(
            Argument('name', data_type=str, required=True),
            Argument('parent_id', data_type=int, required=False),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        if (form.parent_id != None and PluginCategory.objects.filter(name=form.name, parent__id=form.parent_id).exists()) or (form.parent_id == None and PluginCategory.objects.filter(name=form.name).exists()):
            return JsonResponse(error_message=f'分类名称:({form.name}){__FILED_EXISTS__}')
        parent_category = None
        if form.parent_id != None and form.parent_id > 0:
            if PluginCategory.objects.filter(id=form.parent_id).exists():
                parent_category = PluginCategory.objects.get(id=form.parent_id)
            else:
                return JsonResponse(error_message=f'分类id({form.parent_id}){__FILED_NOT_EXISTS__}')
        category = PluginCategory.objects.create(
            name=form.name,
            parent=parent_category,
            created_user=request.account
        )
        return JsonResponse(category.id)
 
    @admin_required
    def patch(self, request:HttpRequest):
        form, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: PluginCategory.objects.filter(id=id).exists()),
            Argument('name', data_type=str, required=True),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        plugin = PluginCategory.objects.filter(id=form.id).first()
        if (plugin.parent_id != None and PluginCategory.objects.filter(name=form.name, parent__id=plugin.parent_id).exclude(id=form.id).exists()) or (plugin.parent_id == None and PluginCategory.objects.filter(name=form.name).exclude(id=form.id).exists()):
            return JsonResponse(error_message=f'分类名称:({form.name}){__FILED_EXISTS__}')
        return JsonResponse(PluginCategory.objects.filter(id=form.id).update(name=form.name))
    
    @admin_required
    def delete(self, request:HttpRequest):
        request_obj, error = JsonParser(
            Argument('id', data_type=int, required=True, filter_func=lambda id: PluginCategory.objects.filter(id=id).exists()),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
       
        with transaction.atomic():
            savepoint_id = transaction.savepoint()
            try:
                children:PluginCategory = PluginCategory.objects.filter(parent__id=request_obj.id)
                for child in children:
                    child.deleted_at = timezone.now()
                    child.deleted_user = request.account
                    child.save()
                obj:PluginCategory = PluginCategory.objects.filter(id=request_obj.id).first()

                if obj.deleted_at is not None:
                    return JsonResponse(status_code=HttpStatus.HTTP_204_NO_CONTENT)

                obj.deleted_at = timezone.now()
                obj.deleted_user = request.account
                obj.save()
                return JsonResponse(status_code=HttpStatus.HTTP_200_OK)
            except Exception as e:
                transaction.savepoint_rollback(savepoint_id)
                # 事务继续，但是撤销到了savepoint_id指定的状态
                loguru.logger.error(f"删除失败: {e}")
                return JsonResponse(error_message=e)
 
    #构建插件分类的树状结构
    def _build_category_tree(self, categories):
        tree = []
        for category in categories:
            tree.append({
                'id': category.id,
                'name': category.name,
                'children': self._build_category_tree(category.children.all())
            })
        return tree

#插件分类列表
class PluginCategoryListView(View):
    VIEW_MAIN='main'
    VIEW_SECOND='second'
    @admin_required
    def get(self, request:HttpRequest):
        param, error = JsonParser(
            Argument('view', data_type=str, required=True, help=f'视图模型{__FILED_REQUIRED__}', filter_func=lambda name: [self.VIEW_MAIN, self.VIEW_SECOND].__contains__(name)),
            Argument('current', data_type=int, required=False),
            Argument('page_size', data_type=int, required=False),
        ).parse(request.GET)
        if error:
            return JsonResponse(error_message=error)
        try:
            if param.view == self.VIEW_MAIN:
                categories = list(PluginCategory.objects.filter(parent=None))
                page_data = paginate_data(categories, 
                                          current=param.current if param.current != None else 1, 
                                          page_size=param.page_size if param.page_size != None else 10, 
                                          item_handler=lambda category:
                                          {'id':category.id, 'name':category.name, 'children_count': category.children.count(), 'app_count': category.children.aggregate(appcount=models.Count('plugin_category'))['appcount'] } )
                return JsonResponse(page_data)
            else:
                categories = list(PluginCategory.objects.filter(parent__isnull=False))
                page_data = paginate_data(categories, 
                                          current=param.current if param.current != None else 1, 
                                          page_size=param.page_size if param.page_size != None else 10, 
                                          item_handler=lambda category:
                                          {'id':category.id, 'name':category.name, 'parent_name':category.parent.name, 'app_count': category.plugin_category.count() })
                return JsonResponse(page_data)
        except Exception as e:
            loguru.logger.error(f"获取插件分类失败: {e}")
            return JsonResponse(error_message='获取插件分类失败')
  
#操作记录
class OperationLogView(View):
    def post(self, request:HttpRequest):
        form, error = JsonParser(
            Argument('version_id', data_type=int, required=True, help=f'插件版本ID{__FILED_REQUIRED__}'),
            Argument('type', data_type=int, required=True, filter_func=lambda type: [OperationLog.TYPE_OPEN, OperationLog.TYPE_OPEN , OperationLog.TYPE_INSTALL].__contains__(type)),
        ).parse(request.body)
        if error:
            return JsonResponse(error_message=error)
        version = get_object_or_404(PluginVersion, id=form.version_id)
        log = OperationLog.objects.create(
            version=version,
            type=form.type,
            created_user=request.account
        )
        return JsonResponse(log.id)
    def get(self, request:HttpRequest):
        form, error = JsonParser(
            Argument('version_id', data_type=int, required=True, help=f'插件版本ID{__FILED_REQUIRED__}'),
        ).parse(request.GET)
        logs = OperationLog.objects.filter(version__id=form.version_id)
        return JsonResponse([{'id':log.id,'plugin_name':log.version.plugin.name, 'version_no':log.version.version_no, 'type': log.type, 'created_at':log.created_at } for log in logs])
    
 