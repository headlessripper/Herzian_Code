// three ships no types; the 3D memory graph needs only Vector3 (projecting a memory onto the screen).
declare module "three" {
  export class Vector3 {
    constructor(x?: number, y?: number, z?: number);
    x: number; y: number; z: number;
    set(x: number, y: number, z: number): this;
    project(camera: unknown): this;
  }
}
