// three ships no types; the 3D memory graph needs a few classes: projecting a memory onto the screen, and the glow
// sprites that breathe around recalled, selected and newborn memories.
declare module "three" {
  export class Vector3 {
    constructor(x?: number, y?: number, z?: number);
    x: number; y: number; z: number;
    set(x: number, y: number, z: number): this;
    project(camera: unknown): this;
  }
  export class Vector2 { constructor(x?: number, y?: number); x: number; y: number }
  export class Object3D {
    position: Vector3; scale: Vector3 & { setScalar(s: number): Vector3 }; visible: boolean;
    add(...o: Object3D[]): this; remove(...o: Object3D[]): this;
  }
  export class Group extends Object3D {}
  export class CanvasTexture { constructor(canvas: HTMLCanvasElement); dispose(): void }
  export class SpriteMaterial {
    constructor(p?: { map?: CanvasTexture; color?: string; transparent?: boolean; opacity?: number; depthWrite?: boolean; blending?: number });
    opacity: number; color: { set(c: string): void }; dispose(): void;
  }
  export class Sprite extends Object3D { constructor(m?: SpriteMaterial); material: SpriteMaterial }
  export const AdditiveBlending: number;
  export const NormalBlending: number;
}
declare module "three/examples/jsm/postprocessing/UnrealBloomPass.js" {
  import type { Vector2 } from "three";
  export class UnrealBloomPass {
    constructor(resolution: Vector2, strength: number, radius: number, threshold: number);
    strength: number; enabled: boolean;
  }
}
