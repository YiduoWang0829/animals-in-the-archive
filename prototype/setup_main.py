"""Rooms for the site's three main paintings (prototype): work.json (title, look, palette), the
painting at full resolution, figures_spec.json from the site's own cut-out sprites of the standing
painted animals (assets/hosts), scene.txt and the floor description.
Usage: python setup_main.py"""
import json, os
import numpy as np, cv2
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
HOSTS = json.load(open(os.path.join(SITE, 'assets/hosts/hosts.json')))
REAL_H = {'eden-lion': 1.0, 'eden-horse': 1.6, 'eden-deer': 1.75, 'eden-rabbit': 0.25, 'eden-dog': 0.32, 'eden-peacock': 1.1,
          'hicks-ox': 1.6, 'hicks-leopard2': 0.9, 'hicks-lion': 1.25, 'hicks-cub': 0.45, 'hicks-calf': 0.6, 'hicks-goat': 0.6,
          'hicks-leopard': 0.55, 'marc-deer': 1.9, 'marc-boar': 0.85}
WORKS = {
  'eden': dict(file='assets/paintings/hd/garden-of-eden.jpg', title='The Garden of Eden with the Fall of Man', artist='Jan Brueghel the Elder and Peter Paul Rubens', date='1615', look='oil',
     standing=['eden-lion', 'eden-horse', 'eden-deer', 'eden-peacock', 'eden-dog', 'eden-rabbit'], ref='eden-horse',
     scene='the Garden of Eden in 1615, a lush paradise meadow with tall trees, rich foliage, fruit, a stream, soft green grass and many animals in the distance, a luminous sky, Flemish oil painting by Jan Brueghel the Elder, fine detailed brushwork',
     floor='seen from straight above: lush green meadow grass with small flowers and fallen leaves, fine detailed Flemish oil painting'),
  'hicks': dict(file='assets/paintings/hd/peaceable-kingdom.jpg', title='The Peaceable Kingdom', artist='Edward Hicks', date='1834', look='flat',
     standing=['hicks-ox', 'hicks-leopard2', 'hicks-calf', 'hicks-goat', 'hicks-cub', 'hicks-leopard'], ref='hicks-ox',
     scene='an American river landscape in naive folk art style of 1834, a dark earth bank with big rounded trees, a calm river, distant hills and a pale sky, flat simple colours, painted by Edward Hicks',
     floor='seen from straight above: dark brown earth with a few tufts of grass, naive American folk painting, flat simple colour'),
  'marc': dict(file='assets/paintings/hd/fate-of-the-animals.jpg', title='The Fate of the Animals', artist='Franz Marc', date='1913', look='facet',
     standing=['marc-deer', 'marc-boar'], ref='marc-deer',
     scene='an expressionist forest torn apart by crystalline shards of red, green, blue and orange light, broken trees and splintered beams, painted by Franz Marc in 1913, faceted cubist forms, bold saturated colour',
     floor='seen from straight above: forest ground broken into angular shards of deep green, red, ochre and blue, expressionist painting by Franz Marc'),
}
for wid, w in WORKS.items():
    out = os.path.join(HERE, 'rooms', wid); os.makedirs(os.path.join(out, 'hires'), exist_ok=True)
    img = Image.open(os.path.join(SITE, w['file'])).convert('RGB'); img.save(os.path.join(out, 'hires', 'painting.jpg'), quality=95)
    a = np.array(img.resize((200, int(200 * img.size[1] / img.size[0])))).reshape(-1, 3).astype(np.float32)
    _, lab, cen = cv2.kmeans(a, 8, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5), 3, cv2.KMEANS_PP_CENTERS)
    cnt = np.bincount(lab.ravel(), minlength=8) / len(lab)
    order = np.argsort(cen.sum(1))
    pal = [{'c': '#%02x%02x%02x' % tuple(int(v) for v in cen[k]), 'w': round(float(cnt[k]), 3)} for k in order]
    json.dump({'id': wid, 'file': w['file'], 'title': w['title'], 'artist': w['artist'], 'date': w['date'], 'look': w['look'], 'palette': pal, 'parts': []},
              open(os.path.join(out, 'work.json'), 'w'), indent=1)
    W, H = img.size
    figs = []
    for h in w['standing']:
        b = HOSTS[h]['box']; sx, sy = W / HOSTS[h]['size'][0], H / HOSTS[h]['size'][1]
        figs.append({'name': h, 'kind': h.split('-')[1].rstrip('0123456789'), 'type': 'animal', 'sprite': f'assets/hosts/{h}.png',
                     'box': [b[0] * sx / W, b[1] * sy / H, b[2] * sx / W, b[3] * sy / H], 'pos': [], 'neg': []})
    json.dump({'note': 'figures = the site\'s own cut-outs of the standing painted animals', 'figures': figs,
               'scale_ref': {'name': w['ref'], 'height': REAL_H[w['ref']]}, 'floor': w['floor']}, open(os.path.join(out, 'figures_spec.json'), 'w'), indent=1)
    open(os.path.join(out, 'scene.txt'), 'w').write(w['scene'])
    print(wid, img.size, len(figs), 'figures')
