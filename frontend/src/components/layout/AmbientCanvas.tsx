'use client';

import { useRef, useMemo } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import * as THREE from 'three';

export interface AmbientParams {
  opacity: number;
  sat: number;
  speed: number;
  warp: number;
}

const VERT = `
  varying vec2 vUv;
  void main(){
    vUv = uv;
    gl_Position = vec4(position.xy, 0.0, 1.0);
  }
`;

// Apple Music "Now Playing" style - cinematic fog effect.
// Color palette matched EXACTLY to the Apple "After Hours" reference screenshot:
//   - Dark charcoal-grey base (whole screen)
//   - Muted teal-green (upper-right region)
//   - Forest green / slate-green (right and center)
//   - Dark olive-grey (left side)
//   - Warm dark teal (transitions)
// Full-screen coverage - NO transparent areas, NO dark black corners.
// Colors shift and morph slowly across the whole viewport like thick fog.
const FRAG = `
  precision highp float;
  varying vec2 vUv;
  uniform float uTime;
  uniform float uOpacity;
  uniform float uSat;
  uniform float uAspect;

  float hash(vec2 p){ return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
  float noise(vec2 p){
    vec2 i=floor(p),f=fract(p),u=f*f*(3.0-2.0*f);
    return mix(mix(hash(i),hash(i+vec2(1,0)),u.x),
               mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),u.x),u.y);
  }
  float fbm(vec2 p){
    float v=0.0,a=0.5;
    for(int i=0;i<4;i++){v+=a*noise(p);p=p*2.1+vec2(1.7,9.2);a*=0.5;}
    return v;
  }
  float G(vec2 uv,vec2 c,float r){
    vec2 d=(uv-c)*vec2(uAspect,1.0);
    return exp(-dot(d,d)/(r*r));
  }

  void main(){
    vec2 uv = vUv;
    float t  = uTime;

    // Smooth fog warp
    vec2 warpUV = uv + 0.12*vec2(
      fbm(uv*1.0 + vec2(0.0, t*0.035)),
      fbm(uv*1.0 + vec2(5.2, t*0.030))
    );

    // --- COLOR PALETTE from Apple "After Hours" reference ---
    // Measured approximate sRGB values from the reference screenshot:
    vec3 BASE      = vec3(0.160, 0.175, 0.165); // dark charcoal-grey (whole screen floor)
    vec3 TEAL      = vec3(0.175, 0.310, 0.250); // muted teal-green (upper-right)
    vec3 FOREST    = vec3(0.155, 0.255, 0.205); // forest green (right center)
    vec3 SLATE     = vec3(0.145, 0.180, 0.168); // dark slate (left, cooler)
    vec3 OLIVE     = vec3(0.160, 0.210, 0.175); // olive-grey (transitions)
    vec3 DEEP_TEAL = vec3(0.120, 0.200, 0.165); // deepest teal (shadows)

    // --- 6 independently-moving color regions ---
    // Each covers a large area; together they tile the ENTIRE screen.

    // Region 1: Teal - sweeps upper-right to center
    float t1=t*0.13; vec2 p1=vec2(0.75+0.45*sin(t1),      0.72+0.38*sin(t1*1.3+1.0));
    float b1=G(warpUV,p1,0.72);

    // Region 2: Forest green - right side, full vertical travel
    float t2=t*0.10; vec2 p2=vec2(0.85+0.38*sin(t2+0.8),  0.45+0.55*sin(t2*1.4+2.1));
    float b2=G(warpUV,p2,0.65);

    // Region 3: Olive - left side sweep
    float t3=t*0.16; vec2 p3=vec2(0.18+0.42*sin(t3+1.5),  0.55+0.50*sin(t3*1.2+0.3));
    float b3=G(warpUV,p3,0.62);

    // Region 4: Deep teal - large, slow, covers center
    float t4=t*0.07; vec2 p4=vec2(0.50+0.48*sin(t4+2.8),  0.50+0.44*sin(t4*1.5+1.6));
    float b4=G(warpUV,p4,1.05); // huge - ensures full coverage

    // Region 5: Slate - upper-left
    float t5=t*0.14; vec2 p5=vec2(0.20+0.50*sin(t5+3.4),  0.78+0.36*sin(t5*1.2+0.7));
    float b5=G(warpUV,p5,0.60);

    // Region 6: Forest - lower center diagonal
    float t6=t*0.18; vec2 p6=vec2(0.55+0.50*sin(t6+4.1),  0.28+0.48*sin(t6*1.3+2.4));
    float b6=G(warpUV,p6,0.58);

    // Compose: start from BASE, blend color regions using smooth mix
    vec3 col = BASE;
    col = mix(col, DEEP_TEAL, clamp(b4*1.0, 0.0, 1.0));
    col = mix(col, SLATE,     clamp(b5*1.1, 0.0, 1.0));
    col = mix(col, OLIVE,     clamp(b3*1.0, 0.0, 1.0));
    col = mix(col, FOREST,    clamp(b2*1.1, 0.0, 1.0));
    col = mix(col, FOREST,    clamp(b6*0.9, 0.0, 1.0));
    col = mix(col, TEAL,      clamp(b1*1.2, 0.0, 1.0)); // teal strongest, on top

    col = clamp(col, 0.0, 1.0);

    // Saturation control
    float luma = dot(col, vec3(0.299,0.587,0.114));
    col = mix(vec3(luma), col, uSat);

    // Full coverage - no transparency
    gl_FragColor = vec4(col, uOpacity);
  }
`;

function FlowPlane({ params }: { params: AmbientParams }) {
  const matRef = useRef<THREE.ShaderMaterial>(null);
  const cur    = useRef<AmbientParams>({ ...params });

  const uniforms = useMemo(() => ({
    uTime:    { value: 0 },
    uOpacity: { value: cur.current.opacity },
    uSat:     { value: cur.current.sat },
    uAspect:  { value: 16 / 9 },
  }), []);

  useFrame((state, dt) => {
    const m = matRef.current;
    if (!m) return;
    const k = 1 - Math.pow(0.0001, dt);
    cur.current.opacity += (params.opacity - cur.current.opacity) * k;
    cur.current.sat     += (params.sat     - cur.current.sat)     * k;
    cur.current.speed   += (params.speed   - cur.current.speed)   * k;

    m.uniforms.uTime.value    += dt * cur.current.speed;
    m.uniforms.uOpacity.value  = cur.current.opacity;
    m.uniforms.uSat.value      = cur.current.sat;

    const { width, height } = state.size;
    m.uniforms.uAspect.value = width / Math.max(height, 1);
  });

  return (
    <mesh frustumCulled={false}>
      <planeGeometry args={[2, 2]} />
      <shaderMaterial
        ref={matRef}
        vertexShader={VERT}
        fragmentShader={FRAG}
        uniforms={uniforms}
        transparent
        depthTest={false}
        depthWrite={false}
      />
    </mesh>
  );
}

export default function AmbientCanvas({ params }: { params: AmbientParams }) {
  return (
    <Canvas
      className="cx-ambient-canvas"
      style={{ position:'fixed', inset:0, zIndex:0, pointerEvents:'none' }}
      gl={{ antialias:false, alpha:true, powerPreference:'low-power' }}
      dpr={[1, 1.5]}
      frameloop={params.speed > 0 ? 'always' : 'demand'}
      orthographic
      camera={{ position:[0,0,1] }}
      onCreated={({ gl }) => {
        gl.domElement.addEventListener('webglcontextlost', e => e.preventDefault(), false);
      }}
    >
      <FlowPlane params={params} />
    </Canvas>
  );
}
