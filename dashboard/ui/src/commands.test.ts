import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { CommandMachine, type Command, type Outcome } from './commands'
import { MockProvider } from './demo'
import { ageText, timeText } from './App'
beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())
describe('three independent stages and explicit outcomes', () => {
  for (const command of ['pause', 'resume'] as Command[]) {
    for (const outcome of ['success', 'reject', 'no_response', 'no_confirmation'] as Outcome[]) {
      it(`${command} / ${outcome}`, () => {
        const finished = vi.fn()
        const machine = new CommandMachine(vi.fn(), finished)
        machine.start(command, outcome)
        expect(machine.current?.stages).toEqual(['running', 'waiting', 'waiting'])
        expect(machine.start(command, outcome)).toBeNull()
        vi.advanceTimersByTime(100)
        expect(machine.current?.stages).toEqual(['done', 'running', 'waiting'])
        vi.advanceTimersByTime(500)
        if (outcome === 'success' || outcome === 'no_confirmation') {
          expect(machine.current?.stages).toEqual(['done', 'done', 'running'])
          expect(machine.current?.result).toBe('pending')
        }
        vi.advanceTimersByTime(5000)
        expect(machine.current?.result).toBe(outcome === 'success' ? 'success' : outcome === 'reject' ? 'failed' : 'unknown')
        expect(finished).toHaveBeenCalledTimes(1)
        machine.dispose()
      })
    }
  }
})
it('late/foreign/out-of-order events cannot silently promote a terminal result', () => {
  const finished = vi.fn()
  const m = new CommandMachine(vi.fn(), finished)
  const id = m.start('pause', 'late')!
  m.event(id, 'confirmed')
  expect(m.current?.result).toBe('pending')
  vi.advanceTimersByTime(5100)
  expect(m.current?.result).toBe('unknown')
  vi.advanceTimersByTime(3000)
  m.event(id, 'confirmed')
  expect(m.current?.result).toBe('unknown')
  expect(finished).toHaveBeenCalledTimes(1)
  m.start('resume', 'no_response')
  m.event(id, 'response'); m.event(id, 'confirmed')
  expect(m.current?.stages).toEqual(['running', 'waiting', 'waiting'])
})
it('confirmation timeout exact boundary and late confirmation', () => {
  const m = new CommandMachine(vi.fn(), vi.fn())
  const id = m.start('resume', 'no_confirmation')!
  vi.advanceTimersByTime(5599)
  expect(m.current?.result).toBe('pending')
  vi.advanceTimersByTime(1)
  expect(m.current?.result).toBe('unknown')
  m.event(id, 'confirmed')
  expect(m.current?.result).toBe('unknown')
})
it('reset cancels every timer and result; disconnect is terminal at every stage', () => {
  for (const elapsed of [0, 100, 600]) {
    const finished = vi.fn(), m = new CommandMachine(vi.fn(), finished)
    m.start('resume', 'success'); vi.advanceTimersByTime(elapsed); m.disconnect()
    vi.advanceTimersByTime(10000)
    expect(m.current?.result).toBe('unknown'); expect(finished).toHaveBeenCalledTimes(1)
    m.start('pause', 'success'); m.reset(); vi.advanceTimersByTime(10000)
    expect(m.current).toBeNull(); expect(finished).toHaveBeenCalledTimes(1)
  }
})
it('mock isolation, patrol gating independent of speed, and reset', () => {
  const first = new MockProvider(), second = new MockProvider()
  first.start(); second.start()
  for (const patrol of ['patrolling', 'empty', 'unknown'] as const) {
    first.setPatrol(patrol); first.request('resume'); expect(first.machine.current).toBeNull()
  }
  first.setPatrol('paused'); first.request('pause'); expect(first.machine.current).toBeNull() // 이미 일시정지면 잠김
  first.setPatrol('patrolling'); first.request('pause'); vi.advanceTimersByTime(1500)
  expect(first.machine.current?.result).toBe('pending')
  expect(first.current.snapshot?.motion.current?.linear_speed_mps).toBeGreaterThan(0) // 응답 전엔 속도로 성공을 추정하지 않는다
  vi.advanceTimersByTime(100)
  expect(first.machine.current?.result).toBe('success') // explicit event
  expect(first.current.snapshot?.motion.current?.linear_speed_mps).toBe(0) // 성공이 확인된 뒤에야 가상 로봇이 멈춘다
  expect(first.current.snapshot?.alerts).toHaveLength(1)
  expect(second.current.snapshot?.alerts).toHaveLength(0)
  first.reset('normal'); vi.advanceTimersByTime(10000)
  expect(first.machine.current).toBeNull(); expect(first.current.snapshot?.alerts).toHaveLength(0)
  first.dispose(); second.dispose()
})
it('demo start and stop follow the same command flow as the real screen', () => {
  const demo = new MockProvider(); demo.start()
  demo.request('start'); expect(demo.machine.current).toBeNull()          // 순찰 노드가 돌고 있으면 시작 잠김
  demo.request('stop'); vi.advanceTimersByTime(1600)
  expect(demo.machine.current).toMatchObject({ command: 'stop', result: 'success' })
  expect(demo.current.snapshot?.launcher?.state).toBe('exited')
  expect(demo.current.snapshot?.patrol?.state).toBeNull()                   // 실제처럼 상태 비움
  expect(demo.current.snapshot?.patrol_running).toBe(false)
  demo.request('stop'); expect(demo.machine.current?.command).toBe('stop') // 끈 뒤 다시 종료는 잠김 (새 요청 없음)
  demo.request('start'); vi.advanceTimersByTime(1600)
  expect(demo.machine.current).toMatchObject({ command: 'start', result: 'success' })
  expect(demo.current.snapshot?.patrol?.state).toBe('patrolling')
  demo.setBridgeVersion('legacy')
  expect(demo.current.snapshot?.launcher).toBeNull()
  demo.request('stop'); expect(demo.machine.current?.command).toBe('start') // 이전 Bridge: 종료 잠김
  demo.request('pause'); vi.advanceTimersByTime(1600)
  expect(demo.machine.current).toMatchObject({ command: 'pause', result: 'success' }) // 일시정지·재개는 그대로
  demo.dispose()
})
it('age and Seoul time formatting', () => {
  expect(ageText(null, 10)).toBe('—'); expect(ageText(-3)).toBe('0.0초 전')
  expect(ageText(.3)).toBe('0.3초 전'); expect(ageText(61.8)).toBe('1분 1초 전')
  expect(timeText('2000-01-01T00:00:00Z')).toBe('2000-01-01 09:00:00')
})
