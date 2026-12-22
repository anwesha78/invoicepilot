// Home hero, 3D: a paper invoice floats with a slow mouse-parallax tilt; a scan line sweeps it and the headline fields
// lift off the paper onto cards in the right margin, each tied to its source by a thin leader line.
// Lazy-loaded; Home shows a static version until (and unless) this is ready.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { Html } from '@react-three/drei'
import * as THREE from 'three'
import { FIELDS, SHEET_H, SHEET_W } from './sampleInvoice.js'
import { CARD_H, CARD_W, FieldCard, spread } from './FieldCard.jsx'

const W = 2.15
const H = (W * SHEET_H) / SHEET_W
const SWEEP = 3.2          // seconds for one pass
const PERIOD = 9           // a calm pass every 9 s
const GAP = 0.16           // sheet edge -> card, in world units

export default function Hero3D({ sheet, onReady }) {
  return (
    <Canvas dpr={[1, 2]} camera={{ position: [0, 0, 7.4], fov: 30 }} gl={{ antialias: true, alpha: true, powerPreference: 'low-power' }} flat
      onCreated={() => onReady && onReady()} style={{ position: 'absolute', inset: 0 }} aria-hidden>
      <ambientLight intensity={1.15} />
      <directionalLight position={[2.5, 3, 5]} intensity={0.55} />
      <Sheet sheet={sheet} />
    </Canvas>
  )
}

function useWindowPointer() {
  const p = useRef({ x: 0, y: 0 })
  useEffect(() => {
    const h = (e) => { p.current.x = (e.clientX / window.innerWidth) * 2 - 1; p.current.y = -((e.clientY / window.innerHeight) * 2 - 1) }
    window.addEventListener('pointermove', h, { passive: true })
    return () => window.removeEventListener('pointermove', h)
  }, [])
  return p
}

function softShadowTexture() {
  const c = document.createElement('canvas'); c.width = c.height = 128
  const g = c.getContext('2d')
  const grd = g.createRadialGradient(64, 64, 10, 64, 64, 64)
  grd.addColorStop(0, 'rgba(30,28,25,0.38)'); grd.addColorStop(1, 'rgba(30,28,25,0)')
  g.fillStyle = grd; g.fillRect(0, 0, 128, 128)
  return new THREE.CanvasTexture(c)
}

function glowTexture() {
  const c = document.createElement('canvas'); c.width = 4; c.height = 128
  const g = c.getContext('2d')
  const grd = g.createLinearGradient(0, 0, 0, 128)
  grd.addColorStop(0, 'rgba(196,87,47,0)'); grd.addColorStop(1, 'rgba(196,87,47,0.22)')
  g.fillStyle = grd; g.fillRect(0, 0, 4, 128)
  return new THREE.CanvasTexture(c)
}

function Sheet({ sheet }) {
  const group = useRef()
  const scan = useRef()
  const pointer = useWindowPointer()
  const { size, camera } = useThree()
  const [lifted, setLifted] = useState({})
  const liftedRef = useRef({})
  const t0 = useRef(null)
  const tex = useMemo(() => { const t = new THREE.CanvasTexture(sheet.canvas); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t }, [sheet])
  const shadow = useMemo(softShadowTexture, [])
  const glow = useMemo(glowTexture, [])
  // world units per CSS pixel at the sheet plane: cards are sized in px, the scene in units
  const upp = (2 * camera.position.z * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))) / size.height
  const cardW = CARD_W * upp, cardH = CARD_H * upp
  const shiftX = -(GAP + cardW) / 2                       // centre sheet + card column in the canvas
  const anchors = useMemo(() => {
    const base = FIELDS.map((f) => {
      const [x0, y0, x1, y1] = sheet.rects[f.key]
      return { ...f, cx: ((x0 + x1) / 2 - 0.5) * W, ex: (x1 - 0.5) * W + 0.03, cy: (0.5 - (y0 + y1) / 2) * H, yn: (y0 + y1) / 2 }
    })
    // lay the cards out top to bottom in the right margin, at least one card height apart
    const ys = spread(base.map((a) => -a.cy), cardH * 1.18, -H / 2 + cardH / 2, H / 2 - cardH / 2).map((y) => -y)
    return base.map((a, i) => ({ ...a, tx: W / 2 + GAP, ty: ys[i] }))
  }, [sheet, cardH])
  const cards = useRef([])
  const lines = useMemo(() => anchors.map(() => {
    const g = new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(new Float32Array(9), 3))
    return new THREE.Line(g, new THREE.LineBasicMaterial({ color: '#1E1C19', transparent: true, opacity: 0, depthWrite: false, toneMapped: false }))
  }), [anchors])

  useFrame((state, dt) => {
    if (t0.current === null) t0.current = state.clock.elapsedTime
    const t = state.clock.elapsedTime - t0.current
    const g = group.current
    // parallax tilt toward the pointer + a slow idle drift (kept small so the card column never leaves the canvas)
    const rx = -pointer.current.y * 0.1 + Math.sin(t * 0.5) * 0.02
    const ry = pointer.current.x * 0.14 + Math.cos(t * 0.4) * 0.02
    g.rotation.x += (rx - g.rotation.x) * Math.min(1, dt * 2.5)
    g.rotation.y += (ry - g.rotation.y) * Math.min(1, dt * 2.5)
    g.position.y = Math.sin(t * 0.8) * 0.03
    // scan line
    const phase = (t % PERIOD) / SWEEP
    const s = scan.current
    s.visible = phase <= 1
    if (phase <= 1) {
      s.position.y = H / 2 - phase * H
      if (t < SWEEP + 0.1) anchors.forEach((a) => {
        if (!liftedRef.current[a.key] && phase >= a.yn) { liftedRef.current[a.key] = true; setLifted((l) => ({ ...l, [a.key]: true })) }
      })
    }
    // lifted cards glide from the field to the margin and rise off the paper; the leader follows
    anchors.forEach((a, i) => {
      const c = cards.current[i]
      if (!c) return
      const on = liftedRef.current[a.key]
      const tx = on ? a.tx : a.ex, ty = on ? a.ty : a.cy, tz = on ? 0.3 : 0.01
      const k = Math.min(1, dt * 3)
      c.position.x += (tx - c.position.x) * k
      c.position.y += (ty - c.position.y) * k
      c.position.z += (tz - c.position.z) * k
      const p = lines[i].geometry.attributes.position
      const elbow = W / 2 + GAP * 0.4
      p.setXYZ(0, a.ex, a.cy, 0.012); p.setXYZ(1, Math.min(elbow, c.position.x), a.cy, 0.012); p.setXYZ(2, c.position.x, c.position.y, c.position.z)
      p.needsUpdate = true
      const m = lines[i].material
      m.opacity += ((on ? 0.45 : 0) - m.opacity) * k
    })
  })

  return (
    <group ref={group} position={[shiftX, 0, 0]} rotation={[0, 0, -0.02]}>
      <mesh position={[0.12, -0.18, -0.08]} scale={[W * 1.35, H * 1.2, 1]}>
        <planeGeometry />
        <meshBasicMaterial map={shadow} transparent depthWrite={false} />
      </mesh>
      <mesh>
        <planeGeometry args={[W, H]} />
        <meshBasicMaterial map={tex} toneMapped={false} />
      </mesh>
      {anchors.map((a) => {
        const [x0, y0, x1, y1] = sheet.rects[a.key]
        return lifted[a.key] && (
          <group key={a.key}>
            <mesh position={[a.cx, a.cy, 0.004]}>
              <planeGeometry args={[(x1 - x0) * W, (y1 - y0) * H]} />
              <meshBasicMaterial color="#C4572F" transparent opacity={0.16} depthWrite={false} toneMapped={false} />
            </mesh>
            <mesh position={[a.ex, a.cy, 0.014]}><circleGeometry args={[0.018, 16]} /><meshBasicMaterial color="#C4572F" toneMapped={false} /></mesh>
          </group>
        )
      })}
      {lines.map((l, i) => <primitive key={i} object={l} />)}
      <group ref={scan}>
        <mesh position={[0, 0.09, 0.006]}><planeGeometry args={[W, 0.18]} /><meshBasicMaterial map={glow} transparent depthWrite={false} toneMapped={false} /></mesh>
        <mesh position={[0, 0, 0.008]}><planeGeometry args={[W * 1.02, 0.008]} /><meshBasicMaterial color="#C4572F" toneMapped={false} /></mesh>
      </group>
      {anchors.map((a, i) => (
        <group key={a.key} ref={(el) => (cards.current[i] = el)} position={[a.ex, a.cy, 0.01]}>
          <Html zIndexRange={[20, 0]} style={{ pointerEvents: 'none' }}>
            <div data-card style={{ transform: 'translate(0, -50%)' }}>
              <FieldCard f={a} visible={!!lifted[a.key]} />
            </div>
          </Html>
        </group>
      ))}
    </group>
  )
}
