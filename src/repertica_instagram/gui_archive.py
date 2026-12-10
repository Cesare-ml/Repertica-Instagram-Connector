"""The app's "Copia di sicurezza" and "Il tuo marchio" boxes in the settings."""
from __future__ import annotations

from pathlib import Path

from . import accounts, backup, brand, cloud
from .render import draw_slide


class ArchiveMixin:
    """Methods of the bridge. ``self.service`` (account on screen) and ``self._main`` come from Bridge."""

    # --- the daily copy (one for everything, whichever account is on screen) -----------------
    def do_backup(self) -> dict:
        base = self._main.store.base
        return {**backup.read_config(base), 'default_folder': str(backup.default_folder(base))}

    def do_backup_set(self, folder: str | None = None, enabled: bool | None = None) -> dict:
        base = self._main.store.base
        changes: dict = {}
        if folder:
            changes.update(folder=str(backup.check_folder(base, Path(folder))), last=None, error=None)
        if enabled is not None:
            changes['enabled'] = bool(enabled)
        backup.write_config(base, **changes)
        return self.do_backup()

    def do_backup_now(self) -> dict:
        made = backup.make_backup(self._main.store.base, self._now())
        return {**self.do_backup(), 'new_files': made['new_files']}

    def do_backup_restore(self, folder: str) -> dict:
        base = self._main.store.base
        archives = [base, *(accounts.folder_of(base, name) for name in accounts.list_accounts(base))]
        if any(cloud.enabled(path) for path in archives):
            raise ValueError('Prima spegni il cloud (in Collegamenti): ripristinando con il cloud acceso un post '
                             'potrebbe uscire due volte.')
        return backup.restore(base, Path(str(folder)), self._now())

    # --- the name and logo on drawn slides ----------------------------------------------------
    def do_brand(self) -> dict:
        settings = self.service.settings
        look = brand.brand_for(settings)
        folder = self.service.store.base / 'cache'
        folder.mkdir(parents=True, exist_ok=True)
        preview = folder / 'brand-preview.jpg'
        slide = draw_slide({'layout': 'cover', 'eyebrow': 'Anteprima', 'title': 'Così appaiono le tue slide'}, 1, 3,
                           logo_path=look['logo'], brand=look)
        slide.thumbnail((432, 540))
        slide.save(preview, 'JPEG', quality=88)
        return {'name': brand.read(settings.data_dir).get('name', ''), 'shown_name': look['name'],
                'has_logo': (Path(settings.data_dir) / brand.LOGO).is_file(), 'preview': str(preview)}

    def do_brand_save(self, name: str, logo: str | None = None, remove_logo: bool = False) -> dict:
        brand.save(self.service.settings.data_dir, name, Path(logo) if logo else None, bool(remove_logo))
        return self.do_brand()
