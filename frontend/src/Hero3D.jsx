// Home hero, 3D: a paper invoice floats with a slow mouse-parallax tilt; a scan line sweeps it and the headline fields
// lift off the paper into small cards. Lazy-loaded; Home shows a static version until (and unless) this is ready.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import { Html } from '@react-three/drei'
import * as THREE from 'three'
import { FIELDS, SHEET_H, SHEET_W } from './sampleInvoice.js'
import { FieldCard } from './FieldCard.jsx'

const W = 2.3
const H = (W * SHEET_H) / SHEET_W
const SWEEP = 3.2          // seconds for one pass
const PERIOD = 9           // a calm pass every 9 s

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
  const [lifted, setLifted] = useState({})
  const liftedRef = useRef({})
  const t0 = useRef(null)
  const tex = useMemo(() => { const t = new THREE.CanvasTexture(sheet.canvas); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t }, [sheet])
  const shadow = useMemo(softShadowTexture, [])
  const glow = useMemo(glowTexture, [])
  // field anchors in sheet space (centre of each field box) and where the card settles beside the sheet
  const anchors = useMemo(() => FIELDS.map((f) => {
    const [x0, y0, x1, y1] = sheet.rects[f.key]
    const cx = ((x0 + x1) / 2 - 0.5) * W, cy = (0.5 - (y0 + y1) / 2) * H
    return { ...f, cx, cy, yn: (y0 + y1) / 2, tx: (f.side === 'left' ? -1 : 1) * (W / 2 - 0.55), ty: cy }
  }), [sheet])
  const cards = useRef([])

  useFrame((state, dt) => {
    if (t0.current === null) t0.current = state.clock.elapsedTime
    const t = state.clock.elapsedTime - t0.current
    const g = group.current
    // parallax tilt toward the pointer + a slow idle drift
    const rx = -pointer.current.y * 0.12 + Math.sin(t * 0.5) * 0.02
    const ry = pointer.current.x * 0.2 + Math.cos(t * 0.4) * 0.025
    g.rotation.x += (rx - g.rotation.x) * Math.min(1, dt * 2.5)
    g.rotation.y += (ry - g.rotation.y) * Math.min(1, dt * 2.5)
    g.position.y = Math.sin(t * 0.8) * 0.03
    // scan line
    const phase = (t % PERIOD) / SWEEP
    const s = scan.current
    s.visible = phase <= 1
    if (phase <= 1) {
      s.position.y = H / 2 - phase * H
      if (t < SWEEP + 0.1) anchors.forEach((a, i) => {
        if (!liftedRef.current[a.key] && phase >= a.yn) { liftedRef.current[a.key] = true; setLifted((l) => ({ ...l, [a.key]: true })) }
      })
    }
    // lifted cards glide from the field to the margin and rise off the paper
    anchors.forEach((a, i) => {
      const c = cards.current[i]
      if (!c) return
      const on = liftedRef.current[a.key]
      const tx = on ? a.tx : a.cx, tz = on ? 0.42 : 0.01
      c.position.x += (tx - c.position.x) * Math.min(1, dt * 3)
      c.position.z += (tz - c.position.z) * Math.min(1, dt * 3)
    })
  })

  return (
    <group ref={group} rotation={[0, 0, -0.03]}>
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
          <mesh key={a.key} position={[a.cx, a.cy, 0.004]}>
            <planeGeometry args={[(x1 - x0) * W, (y1 - y0) * H]} />
            <meshBasicMaterial color="#C4572F" transparent opacity={0.16} depthWrite={false} toneMapped={false} />
          </mesh>
        )
      })}
      <group ref={scan}>
        <mesh position={[0, 0.09, 0.006]}><planeGeometry args={[W, 0.18]} /><meshBasicMaterial map={glow} transparent depthWrite={false} toneMapped={false} /></mesh>
        <mesh position={[0, 0, 0.008]}><planeGeometry args={[W * 1.02, 0.008]} /><meshBasicMaterial color="#C4572F" toneMapped={false} /></mesh>
      </group>
      {anchors.map((a, i) => (
        <group key={a.key} ref={(el) => (cards.current[i] = el)} position={[a.cx, a.cy, 0.01]}>
          <Html zIndexRange={[20, 0]} style={{ pointerEvents: 'none' }}>
            <div style={{ transform: `translate(${a.side === 'left' ? '-100%' : '0'}, -50%)` }}>
              <FieldCard f={a} visible={!!lifted[a.key]} />
            </div>
          </Html>
        </group>
      ))}
    </group>
  )
}
