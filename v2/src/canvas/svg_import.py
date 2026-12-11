"""Safe raw-SVG import: keep drawing elements, drop active/external content."""
import re
import xml.etree.ElementTree as ET

_ALLOWED = {'svg','g','path','rect','circle','ellipse','line','polyline',
            'polygon','text','tspan','defs','linearGradient','radialGradient',
            'stop','title','desc'}
_ATTRS = {'id','class','transform','opacity','fill','fill-opacity','fill-rule',
          'stroke','stroke-width','stroke-opacity','stroke-linecap',
          'stroke-linejoin','stroke-dasharray','d','points','x','y','x1','y1',
          'x2','y2','cx','cy','r','rx','ry','width','height','viewBox',
          'font-family','font-size','text-anchor','offset','stop-color',
          'stop-opacity','gradientUnits','gradientTransform','spreadMethod',
          'fx','fy','clip-rule'}
_BAD_VALUE = re.compile(r'(?i)(javascript:|data:|https?:|//|url\s*\(|expression\s*\()')

def _clean(elem):
    tag = elem.tag.rsplit('}', 1)[-1]
    if tag not in _ALLOWED:
        return None
    out = ET.Element(tag)
    for key, value in elem.attrib.items():
        name = key.rsplit('}', 1)[-1]
        if name.lower().startswith('on') or name not in _ATTRS:
            continue
        if _BAD_VALUE.search(value):
            # internal gradient references fill="url(#id)" are safe
            if not re.fullmatch(r'url\(#[A-Za-z_][\w.-]*\)', value.strip()):
                continue
        out.set(name, value)
    out.text = elem.text
    for child in list(elem):
        cleaned = _clean(child)
        if cleaned is not None:
            cleaned.tail = child.tail
            out.append(cleaned)
    return out

def sanitize_svg(text):
    """Return sanitized SVG text; raise ValueError on non-SVG input.

    Scripts, foreignObject, image/use/a, event handlers, hrefs, styles and
    external references are removed. Internal url(#id) gradient refs survive.
    """
    if not isinstance(text, str) or len(text) > 2_000_000:
        raise ValueError('SVG input too large or not text')
    if re.search(r'(?i)<!DOCTYPE|<!ENTITY', text):
        raise ValueError('DOCTYPE/ENTITY not allowed in SVG import')
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ValueError(f'Invalid SVG: {e}') from e
    if root.tag.rsplit('}', 1)[-1] != 'svg':
        raise ValueError('Root element must be <svg>')
    cleaned = _clean(root)
    cleaned.set('xmlns', 'http://www.w3.org/2000/svg')
    return ET.tostring(cleaned, encoding='unicode')
