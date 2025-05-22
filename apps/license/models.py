
from apps.plugin.models import Plugin
from utils.mixin import ModelAudit
from django.db import models
from django.utils import timezone

class Organization(ModelAudit):
    """
    组织机构
    """    
    name = models.CharField(max_length = 100)
    code = models.CharField(max_length = 6, unique=True)

    
    class Meta:
        db_table = 'organization'
        ordering = ('-id',)

class License(ModelAudit):
    """
    授权码
    """  
    key = models.CharField(max_length = 19, unique=True)
    server_info = models.CharField(max_length = 100)
    is_active = models.BooleanField(default=True)
    start_at = models.DateField(default=timezone.now)
    expired_at = models.DateField(default=timezone.now)
    organization = models.ForeignKey(Organization, on_delete=models.SET_NULL, null=True, related_name='licenses')

    class Meta:
        db_table = 'license'
        ordering = ('-id',)

    def to_dto(self) -> dict:
        """将对象所有属性输出为dict

        Raises:
            TypeError: 对象不是 django Model 对象
        Returns:
            dict: Model 实例的所有属性
        """
        dto_model = self.to_dict(selects=['id','key','expired_at','start_at','created_at','server_info','is_active'])
        dto_model['organization_id'] = self.organization.id if self.organization else None
        dto_model['organization_name'] = self.organization.name if self.organization else None
        dto_model['apps'] = [{'id':app.plugin.id, 'name': app.plugin.name } for app in self.apps.all()] if self.apps.exists() else None
        return dto_model

class LicensePlugin(models.Model):
    """
    授权插件
    """  
    license = models.ForeignKey(License, on_delete=models.CASCADE, related_name='apps')
    plugin = models.ForeignKey(Plugin, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'license_plugin'
        unique_together = ('license', 'plugin')

    def __str__(self):
        return f"License: {self.license.key} - Plugin: {self.plugin.name}"