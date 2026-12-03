"""Resolve machine-local paths for the local-image plugin."""

from dataclasses import dataclass
import json
import os
from pathlib import Path


PATH_DEFAULTS = {'models_dir': 'models', 'tools_dir': 'tools', 'downloads_dir': 'downloads'}
PATH_FIELDS = (*PATH_DEFAULTS, 'pilot_dir', 'legacy_media_dir')


@dataclass(frozen=True)
class LocalImagePaths:
    models_dir: Path
    tools_dir: Path
    downloads_dir: Path
    pilot_dir: Path | None
    legacy_media_dir: Path | None

    @classmethod
    def read_settings(cls, workspace):
        config = workspace / 'local-image.json'
        try:
            settings = json.loads(config.read_text(encoding='utf-8-sig'))
        except FileNotFoundError:
            settings = {}
        except (ValueError, OSError) as error:
            raise ValueError(f'无法读取本地图像插件配置 {config}：{error}') from error
        return cls.validate_settings(settings)

    @staticmethod
    def validate_settings(settings):
        if not isinstance(settings, dict) or settings.keys() - set(PATH_FIELDS):
            raise ValueError('本地图像插件配置含无效字段。')
        for key, value in settings.items():
            if not isinstance(value, str) or not value.strip() or '\0' in value:
                raise ValueError(f'{key} 须为有效的目录路径。')
        return settings

    @classmethod
    def load(cls, workspace, *, legacy_home=None, use_existing=True):
        return cls.resolve_settings(workspace, cls.read_settings(workspace), legacy_home=legacy_home,
                                    use_existing=use_existing)

    @classmethod
    def resolve_settings(cls, workspace, settings, *, legacy_home=None, use_existing=True):
        settings = {**PATH_DEFAULTS, **cls.validate_settings(settings)}

        def resolve(value):
            if value:
                return (workspace / Path(value).expanduser()).resolve()
            return None

        return cls(
            models_dir=resolve(settings['models_dir']),
            tools_dir=resolve(settings['tools_dir']),
            downloads_dir=resolve(settings['downloads_dir']),
            pilot_dir=resolve(settings.get('pilot_dir')) if use_existing else None,
            legacy_media_dir=resolve(legacy_home or settings.get('legacy_media_dir')
                                     or os.environ.get('PRISMA_MEDIA_HOME')) if use_existing else None,
        )
