import httpx
import pytest

from courselink_mcp import schools


def test_verify_direct_url_and_https_redirect():
    def handler(request):
        assert request.url.path == '/d2l/api/versions/'
        if request.url.host == 'alias.example.edu':
            return httpx.Response(302, headers={'Location': 'https://lms.example.edu/d2l/api/versions/'})
        assert request.url.host == 'lms.example.edu'
        return httpx.Response(200, json=[{'ProductCode': 'lp'}])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert schools.resolve('alias.example.edu/d2l/home', client=client) == schools.School(
            'alias.example.edu', 'https://lms.example.edu')


def test_preset_uses_versions_endpoint_not_directory():
    def handler(request):
        assert str(request.url) == 'https://avenue.cllmcmaster.ca/d2l/api/versions/'
        return httpx.Response(200, json=[{'ProductCode': 'lp'}])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert schools.resolve('McMASTER', client=client).name == 'McMaster University'


def institution(name, *urls):
    return {'properties': {'name': name}, 'links': [{'rel': ['lms'], 'href': url} for url in urls]}


def test_directory_ambiguity_does_not_contact_candidates():
    def handler(request):
        assert str(request.url) == schools.DIRECTORY_URL + '?contains=Example'
        return httpx.Response(200, json={'entities': [
            institution('Example University', 'https://one.example.edu', 'http://unsafe.example.edu'),
            institution('Example College', 'https://two.example.edu/path', 'https://one.example.edu/dup'),
            {'properties': {'name': 'Other'}, 'links': [{'rel': ['self'], 'href': 'https://other.example.edu'}]},
        ]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert schools.resolve('Example', client=client) == [
            schools.School('Example University', 'https://one.example.edu'),
            schools.School('Example College', 'https://two.example.edu'),
        ]


def test_single_directory_result_is_verified():
    def handler(request):
        if request.url.host == 'lms-disco.api.brightspace.com':
            return httpx.Response(200, json={'entities': [institution('Example', 'https://lms.example.edu')]})
        assert str(request.url) == 'https://lms.example.edu/d2l/api/versions/'
        return httpx.Response(200, json=[{'ProductCode': 'le'}])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert schools.resolve('Example', client=client).name == 'Example'


@pytest.mark.parametrize(('value', 'reply', 'error'), [
    ('Example', {'entities': []}, 'No Brightspace schools'),
    ('Example', {'entities': 'invalid'}, 'directory unavailable'),
    ('lms.example.edu', [], 'No Brightspace versions'),
    ('lms.example.edu', {'version': '1.0'}, 'No Brightspace versions'),
])
def test_no_verified_school(value, reply, error):
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=reply))) as client:
        with pytest.raises(ValueError, match=error):
            schools.resolve(value, client=client)


def test_verification_never_follows_http_redirect():
    def handler(request):
        assert request.url.scheme == 'https'
        return httpx.Response(302, headers={'Location': 'http://lms.example.edu'})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError, match='HTTPS'):
            schools.resolve('lms.example.edu', client=client)


def test_versions_redirect_to_noncanonical_path_is_rejected_even_with_valid_json():
    def handler(request):
        if request.url.path == '/d2l/api/versions/':
            return httpx.Response(302, headers={'Location': '/versions.json'})
        assert request.url.path == '/versions.json'
        return httpx.Response(200, json=[{'ProductCode': 'lp'}])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError, match='redirected to a different path'):
            schools.resolve('lms.example.edu', client=client)
