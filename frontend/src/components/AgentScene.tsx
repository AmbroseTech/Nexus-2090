import { Line, OrbitControls } from '@react-three/drei'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { useEffect, useMemo, useRef, type RefObject } from 'react'
import * as THREE from 'three'

import { currentState, type Network, type Packet } from '../lib/activity'
import { useTheme } from '../lib/theme'
import { agentInfo, STATE_COLOR, STATE_TEXT } from './agents'
import { cx } from './ui'

interface Props { net: Network; ids: string[]; now: number; replay: boolean; selected: string | null; onSelect?: (id: string) => void }
type Vec = [number, number, number]

const FLIGHT_MS = 2600
const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches

function layout(ids: string[]): Record<string, Vec> {
  const ring = ids.filter((i) => i !== 'commander')
  const out: Record<string, Vec> = { commander: [0, 0.5, 0] }
  ring.forEach((id, i) => {
    const a = (i / ring.length) * Math.PI * 2 - Math.PI / 2 + Math.PI / ring.length
    out[id] = [Math.cos(a) * 5.4, 0, Math.sin(a) * 3.7]
  })
  return out
}

const arc = (a: Vec, b: Vec) =>
  new THREE.QuadraticBezierCurve3(
    new THREE.Vector3(a[0], a[1] + 0.62, a[2]),
    new THREE.Vector3((a[0] + b[0]) / 2, 1.9, (a[2] + b[2]) / 2),
    new THREE.Vector3(b[0], b[1] + 0.62, b[2]),
  )

function Node({ id, at, net, now, selected, onSelect, light }: { id: string; at: Vec; light: boolean } & Omit<Props, 'ids' | 'replay'>) {
  const state = currentState(net.agents[id], now)
  const info = agentInfo(id)
  const core = useRef<THREE.Mesh>(null)
  const halo = useRef<THREE.Mesh>(null)
  const active = state !== 'idle'
  const big = id === 'commander' ? 1.35 : 1
  useFrame(({ clock }) => {
    if (!core.current || !halo.current) return
    const t = clock.elapsedTime
    const beat = active && !reduced() ? 1 + Math.sin(t * 4.2) * 0.12 : 1
    core.current.scale.setScalar(beat)
    if (active && !reduced()) core.current.rotation.y = t * 1.4
    halo.current.scale.setScalar(active ? 1 + ((t * 0.7) % 1) * 0.55 : 1)
    ;(halo.current.material as THREE.MeshBasicMaterial).opacity = active ? 0.55 * (1 - ((t * 0.7) % 1)) : 0
  })
  return (
    <group position={at} scale={big}>
      <mesh onClick={() => onSelect?.(id)} rotation={[0, Math.PI / 6, 0]}>
        <cylinderGeometry args={[0.82, 0.92, 0.16, 6]} />
        <meshStandardMaterial color={light ? '#d5d9e6' : '#171925'} metalness={0.55} roughness={0.35} emissive={info.color} emissiveIntensity={selected === id ? 0.35 : active ? 0.14 : 0.03} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.09, 0]}>
        <ringGeometry args={[0.68, 0.72, 6]} />
        <meshBasicMaterial color={active ? STATE_COLOR[state] : info.color} transparent opacity={active ? 1 : 0.5} />
      </mesh>
      <mesh ref={halo} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.02, 0]}>
        <ringGeometry args={[0.94, 1.0, 48]} />
        <meshBasicMaterial color={STATE_COLOR[state]} transparent opacity={0} />
      </mesh>
      <mesh ref={core} position={[0, 0.62, 0]} onClick={() => onSelect?.(id)}>
        <octahedronGeometry args={[0.27, id === 'commander' ? 1 : 0]} />
        <meshStandardMaterial color={info.color} emissive={info.color} emissiveIntensity={active ? 1.5 : light ? 0.15 : 0.4} roughness={0.25} />
      </mesh>
      {active && (
        <mesh position={[0, 0.85, 0]}>
          <cylinderGeometry args={[0.13, 0.5, 1.5, 24, 1, true]} />
          <meshBasicMaterial color={STATE_COLOR[state]} transparent opacity={0.13} side={THREE.DoubleSide} depthWrite={false} />
        </mesh>
      )}
    </group>
  )
}

/** Moves the camera back in narrow containers so the outer agents stay in frame. */
function Fit() {
  const camera = useThree((s) => s.camera)
  const aspect = useThree((s) => s.size.width / s.size.height)
  useEffect(() => {
    camera.position.setLength(11.8 * Math.max(1, 1.9 / aspect))
  }, [camera, aspect])
  return null
}

const LABEL = new THREE.Vector3()

/** Keeps the HTML labels, which live outside the canvas, under their agents. */
function Labels({ pos, box }: { pos: Record<string, Vec>; box: RefObject<HTMLDivElement | null> }) {
  useFrame(({ camera, size }) => {
    for (const el of box.current?.children ?? []) {
      const id = (el as HTMLElement).dataset.agent!
      if (!pos[id]) continue
      const k = id === 'commander' ? 1.35 : 1
      LABEL.set(pos[id][0], pos[id][1] - 0.42 * k, pos[id][2] + 0.75 * k).project(camera)
      ;(el as HTMLElement).style.transform = `translate(-50%, -50%) translate(${((LABEL.x + 1) / 2) * size.width}px, ${((1 - LABEL.y) / 2) * size.height}px)`
    }
  })
  return null
}

/** One particle per message that was really sent. It flies once, when the message arrives. */
function Flight({ packet, curve, replay }: { packet: Packet; curve: THREE.QuadraticBezierCurve3; replay: boolean }) {
  const ref = useRef<THREE.Mesh>(null)
  const born = useRef(0)
  useFrame(() => {
    if (!ref.current) return
    born.current ||= replay ? Date.now() : Math.max(packet.at, Date.now() - FLIGHT_MS)
    const t = (Date.now() - born.current) / FLIGHT_MS
    ref.current.visible = t >= 0 && t < 1
    if (ref.current.visible) ref.current.position.copy(curve.getPoint(t))
  })
  return (
    <mesh ref={ref} visible={false}>
      <sphereGeometry args={[0.1, 12, 12]} />
      <meshBasicMaterial color={agentInfo(packet.from).color} />
    </mesh>
  )
}

export default function AgentScene({ net, ids, now, replay, selected, onSelect }: Props) {
  const light = useTheme().theme === 'light'
  const key = ids.join()
  const pos = useMemo(() => layout(key.split(',')), [key])
  const pairs = Object.keys(net.links).filter((k) => k.split('|').every((x) => pos[x]))
  const recent = net.packets.filter((p) => pos[p.from] && pos[p.to] && p.from !== p.to && (replay || now - p.at < 20_000)).slice(-10)
  const box = useRef<HTMLDivElement>(null)
  // Idle scenes render only when something changes, so they do not take processor time from local models.
  const moving = !reduced() && (replay || ids.some((id) => currentState(net.agents[id], now) !== 'idle') || recent.length > 0)
  return (
    <>
    <Canvas frameloop={moving ? 'always' : 'demand'} dpr={[1, 1.5]} camera={{ position: [0, 6.8, 9.6], fov: 40 }} gl={{ antialias: true, alpha: true }}>
      <Fit />
      <Labels pos={pos} box={box} />
      <ambientLight intensity={light ? 2.2 : 0.9} />
      <pointLight position={[0, 5, 1]} intensity={light ? 40 : 60} color="#9a80ff" />
      <pointLight position={[6, 4, -5]} intensity={35} color="#3fd8e8" />
      <gridHelper args={[26, 40, light ? '#aab1c8' : '#2c2f4a', light ? '#c6cbdb' : '#171929']} position={[0, -0.12, 0]} />
      {[2.1, 5.4].map((r) => (
        <mesh key={r} rotation={[-Math.PI / 2, 0, 0]} scale={[1, 0.69, 1]} position={[0, -0.09, 0]}>
          <ringGeometry args={[r, r + 0.025, 96]} />
          <meshBasicMaterial color={light ? '#8d95b3' : '#3a3f63'} />
        </mesh>
      ))}
      {pairs.map((k) => {
        const [a, b] = k.split('|')
        const n = net.links[k]
        return <Line key={k} points={arc(pos[a], pos[b]).getPoints(28)} color={light ? '#5636d4' : '#8b78ff'} lineWidth={1 + Math.min(1.6, n * 0.15)} transparent opacity={0.28 + Math.min(0.42, n * 0.05)} />
      })}
      {recent.map((p) => <Flight key={p.id} packet={p} curve={arc(pos[p.from], pos[p.to])} replay={replay} />)}
      {ids.map((id) => <Node key={id} id={id} at={pos[id]} net={net} now={now} selected={selected} onSelect={onSelect} light={light} />)}
      <OrbitControls enablePan={false} enableZoom={false} minPolarAngle={0.5} maxPolarAngle={1.25} minAzimuthAngle={-0.9} maxAzimuthAngle={0.9} />
    </Canvas>
      <div ref={box} className="pointer-events-none absolute inset-0 overflow-hidden">
        {ids.map((id) => {
          const state = currentState(net.agents[id], now)
          const label = (
            <>
              <span className="font-display text-[13px] font-semibold capitalize">{agentInfo(id).name}</span>
              <span className="text-[11px]" style={{ color: state !== 'idle' ? `color-mix(in srgb, ${STATE_COLOR[state]} 75%, var(--text))` : 'var(--muted)' }}>{STATE_TEXT[state]}</span>
            </>
          )
          const style = cx('absolute left-0 top-0 flex flex-col items-center whitespace-nowrap rounded-md px-1.5 py-0.5 text-center leading-tight', selected === id && 'bg-raised')
          return onSelect
            ? <button key={id} type="button" data-agent={id} onClick={() => onSelect(id)} className={cx(style, 'pointer-events-auto')}>{label}</button>
            : <div key={id} data-agent={id} className={style}>{label}</div>
        })}
      </div>
    </>
  )
}
