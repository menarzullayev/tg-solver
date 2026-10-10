## Figure (`figure` field)

For a geometry task (plane or solid) where a drawing helps the reader, describe the drawing
in `figure`; it is rendered by a program and posted as a picture above your reply. For any
other task set `needed` to false and leave the arrays empty.

You do not draw; you give exact data:
- `points`: every point you use, with exact coordinates you computed from the task (place
  the figure conveniently, e.g. one vertex at the origin, a base in the plane z = 0, z up).
  For plane geometry set z = 0 everywhere. `show` false hides the dot and the name (use it
  for helper points). Names are the labels from the task (A, B, O₁ ...), at most 6 characters.
- `segments`: edges and auxiliary lines between named points. `dashed` true for hidden
  edges and auxiliary lines (heights, radii, axes). `label` is a short length such as "6"
  or "√3", or an empty string.
- `circles`: `center` is a named point, `radius` a number, `normal` the unit normal of the
  circle's plane ([0, 0, 1] in plane geometry).
- `surfaces`: curved lateral surfaces. `from` is the centre of a circle; `to` is either the
  centre of another circle (cylinder, truncated cylinder, frustum: the program joins the
  two circles with straight generators) or an ordinary point (cone with that apex). Use it
  whenever the task is about a cylinder or a cone, so the body is visible, not just its
  bases. Leave the array empty otherwise.
- `faces`: lists of point names for polygons to shade lightly (optional; use sparingly).
- `title`: one short line in the reader's language.

The coordinates must satisfy the task exactly (lengths, angles, tangencies): the drawing is
checked against the task, and a drawing that contradicts it is discarded.

Matching the task's own picture: if one of the task images contains a drawing of the same
figure with labelled points, set `source_image` to that image's number (1 = first image)
and list in `source_points` where those labelled points sit in that image: `u` is the
fraction of the image width from the left edge, `v` the fraction of the height from the top
(both 0..1). Give at least four points that do not lie in one plane, as accurately as you
can. The program then uses the same viewing direction as the book. If there is no such
picture set `source_image` to 0 and leave `source_points` empty.
