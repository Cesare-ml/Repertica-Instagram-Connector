"""The "Nuovo post" screen: the owner picks photos or a video, writes the text, and gets a draft to approve.

Nothing here publishes or approves anything. The window may only show files inside the data folder, so what it has
to preview is copied there while the post is being made.
"""
from __future__ import annotations

import base64
import binascii
import shutil
import uuid
from datetime import timedelta
from io import BytesIO
from pathlib import Path

from PIL import Image

from .media import (MAX_PHOTOS, VIDEO_SUFFIXES, copy_with_index_first, open_photo, probe_video, save_cover,
                    video_problem)

STAGING = 'cache/new-post'


def _files(paths) -> list[Path]:
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        raise ValueError('Scegli almeno una foto o un video')
    files = [Path(p) for p in paths]
    if len(files) > MAX_PHOTOS:
        raise ValueError(f'Al massimo {MAX_PHOTOS} foto in un post')
    for file in files:
        if not file.is_file():
            raise ValueError(f'Non trovo il file {file.name}')
    if len(files) > 1 and any(f.suffix.lower() in VIDEO_SUFFIXES for f in files):
        raise ValueError('Un reel è fatto di un solo video: scegli un video, oppure soltanto foto')
    return files


def _picture(data: str | None) -> bytes | None:
    """A picture the window sends as a ``data:`` address or plain base64."""
    if not data:
        return None
    try:
        return base64.b64decode(str(data).split(',', 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError('Immagine di copertina non valida') from None


class NewPostMixin:
    """Methods of the bridge. ``self.service`` and ``self.do_plan_add`` come from Bridge."""

    def _staging(self) -> Path:
        """A fresh folder for the previews; the ones of earlier attempts are thrown away."""
        root = self.service.store.base / STAGING
        shutil.rmtree(root, ignore_errors=True)       # a video still on screen stays: harmless, removed next time
        folder = root / uuid.uuid4().hex[:8]
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def do_new_post_prepare(self, paths: list) -> dict:
        """Check the chosen files and make what the window needs to show them."""
        files = _files(paths)
        if files[0].suffix.lower() in VIDEO_SUFFIXES:
            source = files[0]
            info = probe_video(source)
            problem = video_problem(info)
            if problem:
                raise ValueError(problem)
            view = self._staging() / f'video{source.suffix.lower()}'
            copy_with_index_first(source, view)
            return {'kind': 'reel', 'video': {'path': str(source), 'view': str(view), 'name': source.name,
                                              'seconds': round(info['seconds'], 1), 'width': info['width'],
                                              'height': info['height'], 'megabytes': round(info['bytes'] / 1_000_000, 1)}}
        opened = [(file, open_photo(file)) for file in files]       # all checked before anything is written
        folder = self._staging()
        photos = []
        for number, (file, image) in enumerate(opened):
            width, height = image.size
            image.thumbnail((360, 450), Image.Resampling.LANCZOS)
            flat = Image.new('RGB', image.size, 'white')
            flat.paste(image, mask=image.getchannel('A'))
            view = folder / f'{number:02d}.jpg'
            flat.save(view, 'JPEG', quality=85)
            photos.append({'path': str(file), 'view': str(view), 'name': file.name, 'width': width, 'height': height})
        return {'kind': 'photos', 'photos': photos}

    def do_new_post_cover(self, path: str) -> dict:
        """A picture chosen as the cover of a reel, ready to be shown."""
        file = Path(str(path))
        if not file.is_file():
            raise ValueError('Non trovo l\'immagine')
        image = open_photo(file).convert('RGB')
        image.thumbnail((1080, 1920), Image.Resampling.LANCZOS)
        out = BytesIO()
        image.save(out, 'JPEG', quality=90)
        return {'data': 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode('ascii')}

    def do_new_post_create(self, paths: list, caption: str = '', background: str = 'paper', cover: str | None = None,
                           frame: str | None = None, when: str | None = None, story: bool = False) -> dict:
        """Make the draft. ``cover``: the picture the owner chose for a reel. ``frame``: a frame of the video, used
        only to recognise the post in the app. ``when``: the date and time the owner wants, if already decided.
        ``story``: publish it as a story (one file, no text)."""
        if story and isinstance(paths, list) and len(paths) > 1:
            raise ValueError('Una storia è fatta di una sola foto o di un solo video')
        files = _files(paths)
        if when:
            planned = self.service._to_utc(when)       # refuse a bad date before making anything
            if planned < self._now() + timedelta(seconds=60):
                raise ValueError('Scegli un orario nel futuro')
        moving = files[0].suffix.lower() in VIDEO_SUFFIXES
        if story:
            made = self.service.create_story(files[0], background)
            if moving and frame:
                self._use_frame(made['id'], _picture(frame))
        elif moving:
            made = self.service.create_reel(files[0], caption, cover=_picture(cover))
            if not cover and frame:
                self._use_frame(made['id'], _picture(frame))
        else:
            made = self.service.create_post(files, caption, background)
        key = self.do_plan_add(made['id'], when)['key'] if when else None
        shutil.rmtree(self.service.store.base / STAGING, ignore_errors=True)
        return {'draft_id': made['id'], 'key': key}

    def _use_frame(self, draft_id: str, frame: bytes) -> None:
        """Replace the drawn placeholder with a real frame (the draft is brand new: nothing was approved)."""
        manifest = self.service.store.get(draft_id)['manifest']
        save_cover(frame, Path(manifest['images'][0]))
