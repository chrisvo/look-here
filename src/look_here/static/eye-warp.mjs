// A bounded local warp for small manual adjustments. Pixels outside the eye
// ellipse are copied exactly. Source pixels are sampled with bilinear filtering.
export function warpEye(source, cx, cy, rx, ry, angle, dx, dy) {
  const { width, height, data } = source;
  const output = new Uint8ClampedArray(data);
  const cosine = Math.cos(angle), sine = Math.sin(angle);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const u = (x - cx) * cosine + (y - cy) * sine;
      const v = -(x - cx) * sine + (y - cy) * cosine;
      const radius = Math.hypot(u / rx, v / ry);
      if (radius >= 1) continue;
      const fade = Math.max(0, Math.min(1, (1 - radius) / .28));
      const weight = fade * fade * (3 - 2 * fade);
      const sx = Math.max(0, Math.min(width - 1, x - dx * weight));
      const sy = Math.max(0, Math.min(height - 1, y - dy * weight));
      const x0 = Math.floor(sx), y0 = Math.floor(sy);
      const x1 = Math.min(width - 1, x0 + 1), y1 = Math.min(height - 1, y0 + 1);
      const fx = sx - x0, fy = sy - y0;
      const destination = (y * width + x) * 4;
      for (let channel = 0; channel < 3; channel++) {
        const top = data[(y0 * width + x0) * 4 + channel] * (1 - fx) + data[(y0 * width + x1) * 4 + channel] * fx;
        const bottom = data[(y1 * width + x0) * 4 + channel] * (1 - fx) + data[(y1 * width + x1) * 4 + channel] * fx;
        output[destination + channel] = top * (1 - fy) + bottom * fy;
      }
    }
  }
  return output;
}
