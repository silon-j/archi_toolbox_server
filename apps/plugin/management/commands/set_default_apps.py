from django.core.management.base import BaseCommand
from apps.account.models import Account
from apps.plugin.models import PluginVersion


class Command(BaseCommand):
    help = '设置默认插件为审核通过'

    def handle(self, *args, **options):
        # 查询是否已存在审核通过的插件版本
        approved_count = PluginVersion.objects.filter(status=PluginVersion.STATUS_PUBLISH).count()

        if approved_count > 0:
            self.stdout.write(self.style.SUCCESS('数据库已存在审核通过的插件版本'))
            return
  
        self.stdout.write(f'开始更新插件版本状态')

        PluginVersion.objects.filter(status=PluginVersion.STATUS_NEW).update(status=PluginVersion.STATUS_PUBLISH)

        self.stdout.write(
            self.style.SUCCESS(f'成功更新插件版本状态')
        )

       
