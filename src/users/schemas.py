from dataclasses import dataclass

from django.contrib import messages


@dataclass
class ProfileUpdateSchema:
    name: str
    bio: str

    @classmethod
    def from_post(cls, request) -> 'ProfileUpdateSchema':
        POST = request.POST
        obj = cls(
            name=POST.get('name', '').strip(),
            bio=POST.get('bio', '').strip(),
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Name is required')
            return False
        if len(self.name) > 200:
            messages.error(self._request, 'Name is too long')
            return False
        return True

    def is_valid_bio(self) -> bool:
        if len(self.bio) > 2000:
            messages.error(self._request, 'Bio is too long')
            return False
        return True

    def is_valid(self) -> bool:
        return all([self.is_valid_name(), self.is_valid_bio()])
