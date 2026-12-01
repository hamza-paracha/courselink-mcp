from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from .config import DEFAULT_BASE_URL, normalize_origin


DIRECTORY_URL = 'https://lms-disco.api.brightspace.com/institutions'
VERSIONS_PATH = '/d2l/api/versions/'


@dataclass(frozen=True)
class School:
    name: str
    base_url: str


PRESETS = (
    (School('University of Guelph', DEFAULT_BASE_URL), ('guelph', 'uoguelph', 'courselink')),
    (School('McMaster University', 'https://avenue.cllmcmaster.ca'), ('mcmaster', 'avenue')),
    (School("Queen's University", 'https://onq.queensu.ca'), ("queen's", 'queens', 'onq')),
    (School('Carleton University', 'https://brightspace.carleton.ca'), ('carleton',)),
    (School('University of Waterloo', 'https://learn.uwaterloo.ca'), ('waterloo', 'uwaterloo')),
)


def _verify(school, client):
    url = school.base_url + VERSIONS_PATH
    try:
        for _ in range(5):
            normalize_origin(url)
            response = client.get(url, follow_redirects=False)
            if response.is_redirect:
                url = urljoin(url, response.headers['location'])
                continue
            response.raise_for_status()
            if response.url.path != VERSIONS_PATH:
                raise ValueError('The versions endpoint redirected to a different path.')
            data = response.json()
            if not isinstance(data, list) or not any(
                isinstance(product, dict) and isinstance(product.get('ProductCode'), str)
                and product['ProductCode'] for product in data
            ):
                break
            return School(school.name, normalize_origin(str(response.url)))
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise ValueError(f'Could not verify Brightspace at {school.base_url}: {exc}') from exc
    raise ValueError(f'No Brightspace versions found at {school.base_url}. Check the school URL.')


def verify(school):
    with httpx.Client(timeout=5) as client:
        return _verify(school, client)


def _search(name, client):
    try:
        response = client.get(DIRECTORY_URL, params={'contains': name})
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get('entities', []), list):
            raise ValueError('Unexpected directory response.')
    except (httpx.HTTPError, ValueError) as exc:
        raise ValueError(f'Brightspace directory unavailable: {exc}. Try the school URL instead.') from exc
    matches = {}
    for entity in data.get('entities', []):
        if not isinstance(entity, dict) or not isinstance(entity.get('properties'), dict):
            continue
        label = entity['properties'].get('name')
        if not isinstance(label, str) or not isinstance(entity.get('links'), list):
            continue
        label = ' '.join(''.join(c if c.isprintable() else ' ' for c in label).split())
        if not label:
            continue
        for link in entity['links']:
            if not isinstance(link, dict) or not isinstance(link.get('rel'), list) or 'lms' not in link['rel']:
                continue
            try:
                origin = normalize_origin(link.get('href'))
            except ValueError:
                continue
            matches.setdefault(origin, School(label, origin))
    return list(matches.values())


def resolve(value, *, client=None):
    """Return a verified school, or a list of directory matches to choose from."""
    if client is None:
        with httpx.Client(timeout=5) as client:
            return resolve(value, client=client)
    value = value.strip()
    if not value:
        raise ValueError('Enter a school name or Brightspace URL.')
    for school, aliases in PRESETS:
        if value.casefold() in (school.name.casefold(), *aliases):
            return _verify(school, client)
    if '://' in value or (' ' not in value and '.' in value):
        origin = normalize_origin(value if '://' in value else 'https://' + value)
        preset = next((school for school, _ in PRESETS if school.base_url == origin), None)
        return _verify(preset or School(urlsplit(origin).netloc, origin), client)
    matches = _search(value, client)
    if not matches:
        raise ValueError(f'No Brightspace schools found for {value!r}. Try the school URL instead.')
    return _verify(matches[0], client) if len(matches) == 1 else matches
