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
  // The voice orb (src/voice/VoiceOrb.tsx): one shaded icosphere.
  export class Color { constructor(r?: number, g?: number, b?: number); setRGB(r: number, g: number, b: number): this; r: number; g: number; b: number }
  export class Scene extends Object3D {}
  export class PerspectiveCamera extends Object3D { constructor(fov: number, aspect: number, near: number, far: number) }
  export class WebGLRenderer {
    constructor(p?: { antialias?: boolean; alpha?: boolean; powerPreference?: string });
    domElement: HTMLCanvasElement;
    setPixelRatio(r: number): void; setSize(w: number, h: number, style?: boolean): void;
    render(scene: Scene, camera: PerspectiveCamera): void; dispose(): void;
  }
  export class IcosahedronGeometry { constructor(radius?: number, detail?: number); dispose(): void }
  export class ShaderMaterial {
    constructor(p: { uniforms: Record<string, { value: unknown }>; vertexShader: string; fragmentShader: string; transparent?: boolean });
    dispose(): void;
  }
  export class Mesh extends Object3D {
    constructor(g: IcosahedronGeometry, m: ShaderMaterial);
    rotation: { x: number; y: number; z: number };
    geometry: IcosahedronGeometry; material: ShaderMaterial;
  }
  export const NormalBlending: number;
}
declare module "three/examples/jsm/postprocessing/UnrealBloomPass.js" {
  import type { Vector2 } from "three";
  export class UnrealBloomPass {
    constructor(resolution: Vector2, strength: number, radius: number, threshold: number);
    strength: number; enabled: boolean;
  }
}
