# This file is part of wger Workout Manager.
#
# wger Workout Manager is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# wger Workout Manager is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License

# Standard Library
import datetime
import json
import secrets
from decimal import Decimal
from unittest import mock

# Django
from django.contrib.auth.models import User
from django.test import SimpleTestCase

# wger
from wger.utils.helpers import (
    BaseImageMixin,
    DecimalJsonEncoder,
    deletion_originates_from_user,
    disable_for_loaddata,
    make_uid,
    normalize_decimal,
    password_generator,
    random_string,
)


class PasswordGeneratorTestCase(SimpleTestCase):
    """
    Tests the password generator
    """

    def test_uses_cryptographically_secure_choice(self):
        """Generated passwords must come from the secrets CSPRNG, not the random module."""
        with mock.patch('secrets.choice', wraps=secrets.choice) as mock_choice:
            password_generator()
        mock_choice.assert_called()

    def test_respects_length_and_excludes_ambiguous_chars(self):
        password = password_generator(20)
        self.assertEqual(len(password), 20)
        self.assertFalse(set(password) & set('I1lO0o'))


class HelperFunctionsTestCase(SimpleTestCase):
    """Test helper behavior independently of the exercise API filters."""

    def test_decimal_json_encoder_formats_decimal_and_date(self):
        """1. Tests DecimalJsonEncoder with Decimal, date, and fallback error."""
        data = {'weight': Decimal('82.5'), 'date': datetime.date(2026, 10, 27)}
        encoded = json.dumps(data, cls=DecimalJsonEncoder)
        self.assertEqual(json.loads(encoded), {'weight': '82.5', 'date': '2026-10-27'})
        with self.assertRaises(TypeError):
            json.dumps({'invalid': object()}, cls=DecimalJsonEncoder)

    def test_disable_for_loaddata_skips_when_raw_is_true_mock(self):
        """2. [MOCK] Signal handler must NOT be called when raw=True."""
        mock_handler = mock.MagicMock()
        decorated = disable_for_loaddata(mock_handler)
        decorated(sender=None, raw=True)
        mock_handler.assert_not_called()

    def test_disable_for_loaddata_calls_handler_when_raw_is_false_mock(self):
        """3. [MOCK] Signal handler MUST be called once when raw=False."""
        mock_handler = mock.MagicMock()
        decorated = disable_for_loaddata(mock_handler)
        decorated('arg1', raw=False)
        mock_handler.assert_called_once_with('arg1', raw=False)

    def test_deletion_originates_from_user_with_stub_queryset(self):
        """4. [STUB] Checks a User instance and a stand-in exposing the queryset model."""
        user_instance = User(username='testuser')
        stub_queryset = type('StubQuerySet', (), {'model': User})()
        other_object = object()
        self.assertTrue(deletion_originates_from_user(user_instance))
        self.assertTrue(deletion_originates_from_user(stub_queryset))
        self.assertFalse(deletion_originates_from_user(other_object))

    def test_make_uid_and_normalize_decimal(self):
        """5. Tests make_uid base64 encoding and normalize_decimal branches."""
        self.assertEqual(make_uid(42), 'NDI')
        self.assertIsNone(normalize_decimal(None))
        self.assertEqual(str(normalize_decimal(Decimal('100.00'))), '100')
        self.assertEqual(str(normalize_decimal(Decimal('12.50'))), '12.5')
        self.assertEqual(normalize_decimal(Decimal('0')), Decimal('0'))

    def test_random_string_with_stub(self):
        """6. [STUB] Replaces secrets.choice with a stub returning 'Z'."""
        with mock.patch('wger.utils.helpers.secrets.choice', return_value='Z'):
            result = random_string(length=6)
        self.assertEqual(result, 'ZZZZZZ')

    def test_base_image_mixin_save_image_with_mocks(self):
        """7. [MOCK + STUB] Tests save_image (both nt and posix branches) without real disk I/O."""
        for os_name in ('nt', 'posix'):
            mixin = BaseImageMixin()
            mixin.image = mock.MagicMock()
            stub_response = mock.Mock(content=b'fake-image-bytes')
            fake_temp = mock.MagicMock()
            with (
                mock.patch('wger.utils.helpers.os.name', os_name),
                mock.patch(
                    'wger.utils.helpers.NamedTemporaryFile', return_value=fake_temp
                ) as mock_temp,
                mock.patch('wger.utils.helpers.File', return_value='wrapped-file') as mock_file,
                mock.patch('wger.utils.helpers.validate_image_static_no_animation') as mock_val,
            ):
                mixin.save_image(stub_response, {'image': 'https://wger.de/media/curl.png'})
            if os_name == 'nt':
                mock_temp.assert_called_once_with()
            else:
                mock_temp.assert_called_once_with(delete=True)
            mock_file.assert_called_once_with(fake_temp)
            fake_temp.write.assert_called_once_with(b'fake-image-bytes')
            fake_temp.flush.assert_called_once()
            mock_val.assert_called_once_with('wrapped-file')
            mixin.image.save.assert_called_once_with('curl.png', 'wrapped-file')

    def test_base_image_mixin_from_json_branches(self):
        """8. Tests BaseImageMixin.from_json with and without uuid/license."""
        license_data = {
            'license_title': 'Example license',
            'license_object_url': 'https://example.org/image',
            'license_author': 'Example author',
            'license_author_url': 'https://example.org/author',
            'license_derivative_source_url': 'https://example.org/source',
        }
        for generate_uuid in (False, True):
            for has_license in (False, True):
                with self.subTest(generate_uuid=generate_uuid, has_license=has_license):
                    data = {} if generate_uuid else {'uuid': 'abc-123'}
                    if has_license:
                        data.update(license_data)
                    obj = BaseImageMixin.from_json(
                        connect_to=None,
                        retrieved_image=None,
                        json_data=data,
                        generate_uuid=generate_uuid,
                        has_license_information=has_license,
                    )
                    if generate_uuid:
                        self.assertFalse(hasattr(obj, 'uuid'))
                    else:
                        self.assertEqual(obj.uuid, 'abc-123')
                    for field, value in license_data.items():
                        if has_license:
                            self.assertEqual(getattr(obj, field), value)
                        else:
                            self.assertFalse(hasattr(obj, field))
