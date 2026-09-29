from django.conf import settings

from core.bunny import delete_file, upload_file


class ProfileService:
    @staticmethod
    def update_profile(user, data):
        user.name = data.name
        user.bio = data.bio
        user.save(update_fields=['name', 'bio', 'updated_at'])
        return user

    @staticmethod
    def set_avatar(user, file_obj, subdomain: str):
        """Upload an avatar image and store its CDN URL on the user."""
        old_url = user.avatar_url
        url = upload_file(file_obj, f'{subdomain}/avatars')
        if old_url:
            ProfileService._delete_cdn(old_url)
        user.avatar_url = url
        user.save(update_fields=['avatar_url', 'updated_at'])
        return user

    @staticmethod
    def clear_avatar(user):
        if user.avatar_url:
            ProfileService._delete_cdn(user.avatar_url)
            user.avatar_url = ''
            user.save(update_fields=['avatar_url', 'updated_at'])
        return user

    @staticmethod
    def _delete_cdn(url: str):
        cdn_base = getattr(settings, 'BUNNY_CDN_BASE', '').rstrip('/')
        if not cdn_base or not url.startswith(cdn_base):
            return
        try:
            delete_file(url[len(cdn_base):].lstrip('/'))
        except Exception:
            pass
