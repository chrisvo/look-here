import assert from "node:assert/strict";
import { warpEye } from "../src/look_here/static/eye-warp.mjs";

const width = 100, height = 80;
const data = new Uint8ClampedArray(width * height * 4);
for (let y = 0; y < height; y++) {
  for (let x = 0; x < width; x++) {
    const i = (y * width + x) * 4;
    data.set([x * 2, y * 3, (x + y) % 256, (x * y) % 256], i);
  }
}
const source = { width, height, data };
assert.deepEqual(warpEye(source, 50, 40, 25, 15, .2, 0, 0), data);
for (const angle of [0, .5, Math.PI / 2]) {
  const output = warpEye(source, 50, 40, 25, 15, angle, 4, -2);
  let changed = 0;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      const u = (x - 50) * Math.cos(angle) + (y - 40) * Math.sin(angle);
      const v = -(x - 50) * Math.sin(angle) + (y - 40) * Math.cos(angle);
      if (Math.hypot(u / 25, v / 15) >= 1) assert.deepEqual(output.slice(i,i+4), data.slice(i,i+4));
      assert.equal(output[i+3], data[i+3]);
      changed += Number(output[i] !== data[i] || output[i+1] !== data[i+1]);
    }
  }
  assert.ok(changed > 0);
  // The fully weighted center samples exactly from the opposite displacement.
  assert.deepEqual(output.slice((40*width+50)*4, (40*width+50)*4+3), data.slice((42*width+46)*4, (42*width+46)*4+3));
}
// A tiny selection at an image edge never samples outside the source buffer.
assert.equal(warpEye(source, 0, 0, 20, 15, .3, 8, 6).length, data.length);
console.log("PASS: zero displacement, directed sampling, unchanged exterior, preserved alpha, rotated ellipses, and image boundaries.");
