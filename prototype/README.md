# Painting → 3D world (prototype)

> The generated worlds and rooms (`rooms/`, `worlds/`, about 1 GB) are not in git; they are in the
> project's OneDrive data folder (link in the portfolio PDF). The scripts here rebuild them.

A separate prototype inside the repository (`prototype/`). It does not change the website; it only
reads the site's painting images and the animal cut-outs found by `tools/v2_analyse.py`.

The painting is the ground truth. Each world is reconstructed from its own painting so that
**from the painter's viewpoint it renders back to the painting pixel for pixel**, and away from it
is solid geometry with real perspective, parallax and occlusion.

## Run

```bash
cd painting3d-prototype
python3 ../animals-in-the-archive/tools/serve.py 8770        # then open http://localhost:8770/viewer.html
../.venv/bin/python -I reconstruct.py <work-id> [...]        # build worlds (ids from js/collection.json, or eden / hicks / marc)
```

Viewer: *Painter's view* · *Walk to the animals* (automatic) · *Explore* (W A S D / arrows, drag
to look; walls are solid) · *Validate* (renders the painter's view at the painting's own size and
compares it with the painting) · *Show inpainted hidden areas* (tints everything that was not
visible in the painting). `?animals=0,2` names the animals of the conversation.

## Pipeline (`reconstruct.py`, ~10–25 s per painting on an M-series Mac)

1. **Camera calibration.** MoGe-2 (Microsoft, monocular geometry) predicts a metric point map,
   normals and the field of view. A RANSAC ground plane (upward-facing points) gives the horizon,
   the tilt and the painter's eye height; the world is levelled so the ground is y = 0.
   Pictures the model reads as a flat painted surface (abstract, decorative, ink on empty silk) are
   detected (depth range < 1.35×) and their painted forms are interpreted in depth instead
   (Depth Anything V2 relative depth along the same calibrated rays).
2. **Beyond the frame.** The canvas is extended by 32 % on every side with LaMa, in the painting's
   own textures; its geometry is predicted with the same camera and joined to the painting's by a
   smooth per-pixel scale field (no step at the border). Original pixels are never changed.
3. **Layers and disocclusion.** The surface is cut wherever depth jumps (no rubber sheets between a
   figure and the wall behind it). Foreground pieces, every detected animal, and the near side of
   every depth edge are treated as occluders; only what they hide is inpainted (LaMa) and given
   geometry, as a hidden background layer that must lie behind what covered it.
4. **Projective texturing.** Every layer is textured in the shader by projecting the image from the
   painter's camera. At the painter's eye the texture is read texel for texel (no filtering), so
   the view is the painting; elsewhere it is mip-mapped. Triangles bridging depth edges (the
   "skin") are drawn only within ~1.2° of the painter's line of sight, and a far shell projected
   with the painting closes any remaining crack, so nothing is lost at the original view and
   nothing is stretched away from it.
5. **Animals.** Each animal's 3D extent comes from its cut-out mask (OWLv2 + SAM, from the site).

## Automatic approach (`viewer.js`, `planApproach`) — the same for every painting

* the group: the most prominent animal (largest as seen from the painter) and its nearest
  companions, at most three (or the animals named by the conversation);
* the end pose keeps the painter's direction of view (minimal turning); its distance holds the
  group with some surroundings in one frame, is at least a third of the way in, and is never
  closer than the painting has detail for (the group at most ~2× its painted size on screen);
* alternatives (turning up to ±50°, stepping back) are scored by how many animals are in clear
  view (ray tests against the reconstructed geometry) and whether the path is free; a blocked
  path gets a side-step waypoint;
* the walk follows a smooth curve at ~0.9 m/s with a faint step rhythm, the gaze eases from the
  painting's centre to the group, the field of view eases to the one that holds the group;
  then the camera stays still for the conversation.

## Results (validation = painter's view rendered at the painting's resolution vs the painting)

| Work | Kind of space | PSNR | pixels within 2/255 | Approach |
|---|---|---|---|---|
| Ochtervelt, *A Nurse and a Child in an Elegant Foyer* (1663) | architecture, interior | 42.7 dB | 99.78 % | 0.5 m, to the dog, child and nurse in frame |
| Brueghel & Rubens, *Garden of Eden* (c. 1615) | dense landscape | 108 dB | 100 % | 1.6 m, horse, bird, lion |
| Hicks, *Peaceable Kingdom* (c. 1834) | folk, crowded foreground | 108 dB | 100 % | 1.1 m, ox, lion, bear |
| Jongkind, *The Towpath* (1864) | deep landscape | 57.9 dB | 99.99 % | 11.8 m along the towpath to the donkey |
| Mori Sosen, *Monkeys in a Cherry Tree* (c. 1800) | ink on empty silk | 71.1 dB | 100 % | 2.4 m, two monkeys and a bird |
| Marc, *Fate of the Animals* (1913) | abstract | 38.6 dB | 99.93 % | 0.8 m, deer and boars |

## Known limits (honest)

* Everything not visible in the painting is inferred from a single image. Close to hidden areas,
  beyond the frame, and behind thin structures against the sky (tree tops), geometry and texture
  are softer and can smear. The *Show inpainted hidden areas* button shows exactly where.
* Abstract works and ink paintings on empty silk become deep reliefs of their painted forms, not
  walkable landscapes: there is no painted space to recover.
* The ground fit finds no level ground in some crowded pictures (Eden, Hicks); those use a level
  camera, which is right for these works but not measured.
* Data per world is 10–30 MB (mesh + lossless texture); for the website it would be decimated and
  compressed (Draco / KTX2).
