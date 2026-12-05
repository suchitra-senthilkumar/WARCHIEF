import type { TransformData } from "./types";

/** Solve an 8x8 linear system (Gaussian elimination) for a 3x3 homography mapping src -> dst. */
export function computeHomography(
  src: [number, number][],
  dst: [number, number][],
): number[][] {
  const A: number[][] = [];
  const b: number[] = [];

  for (let i = 0; i < 4; i++) {
    const [x, y] = src[i];
    const [u, v] = dst[i];
    A.push([x, y, 1, 0, 0, 0, -u * x, -u * y]);
    b.push(u);
    A.push([0, 0, 0, x, y, 1, -v * x, -v * y]);
    b.push(v);
  }

  const n = 8;
  for (let col = 0; col < n; col++) {
    let pivot = col;
    for (let row = col + 1; row < n; row++) {
      if (Math.abs(A[row][col]) > Math.abs(A[pivot][col])) pivot = row;
    }
    [A[col], A[pivot]] = [A[pivot], A[col]];
    [b[col], b[pivot]] = [b[pivot], b[col]];

    const div = A[col][col] || 1e-12;
    for (let j = col; j < n; j++) A[col][j] /= div;
    b[col] /= div;

    for (let row = 0; row < n; row++) {
      if (row === col) continue;
      const factor = A[row][col];
      for (let j = col; j < n; j++) A[row][j] -= factor * A[col][j];
      b[row] -= factor * b[col];
    }
  }

  return [
    [b[0], b[1], b[2]],
    [b[3], b[4], b[5]],
    [b[6], b[7], 1],
  ];
}

export function buildTransformFromCorners(corners: {
  top: [number, number];
  right: [number, number];
  bottom: [number, number];
  left: [number, number];
}, imageSize?: { width: number; height: number }): TransformData {
  const imgPts: [number, number][] = [
    corners.top,
    corners.right,
    corners.bottom,
    corners.left,
  ];
  const gridPts: [number, number][] = [
    [0, 0],
    [44, 0],
    [44, 44],
    [0, 44],
  ];
  return {
    grid: 44,
    corners,
    matrix: computeHomography(imgPts, gridPts),
    inverse_matrix: computeHomography(gridPts, imgPts),
    image_size: imageSize,
  };
}

export function projectPoint(matrix: number[][], x: number, y: number): [number, number] {
  const w = matrix[2][0] * x + matrix[2][1] * y + matrix[2][2];
  const denom = Math.abs(w) < 1e-9 ? 1e-9 : w;
  return [
    (matrix[0][0] * x + matrix[0][1] * y + matrix[0][2]) / denom,
    (matrix[1][0] * x + matrix[1][1] * y + matrix[1][2]) / denom,
  ];
}
