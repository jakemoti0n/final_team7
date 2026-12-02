import { describe, expect, it } from 'vitest'
import { countsText, judgementText, parseEcoStatus, resetErrorText, resetQuestion, type EcoStatus } from './eco'

const base: EcoStatus = {
  eco: { state: 'initial' }, receiving: true, last_received_at: '2026-12-02T05:00:00Z', age_s: 12, quality: 'ok',
  since_reset: { correct: 3, total: 5 }, reset_at: '2026-12-02T01:00:00Z', reset_pending: false, min_samples: 20, saved: true,
}

describe('분리수거 수거함 카드', () => {
  it('서버 응답 모양을 검사한다', () => {
    expect(parseEcoStatus(base)).toEqual(base)
    expect(parseEcoStatus({ ...base, since_reset: null, last_received_at: null, age_s: null, quality: null })).not.toBeNull()
    expect(parseEcoStatus(null)).toBeNull()
    expect(parseEcoStatus({ ...base, eco: { state: 'great' } })).toBeNull()
    expect(parseEcoStatus({ ...base, since_reset: { correct: 6, total: 5 } })).toBeNull()
    expect(parseEcoStatus({ ...base, since_reset: { correct: -1, total: 5 } })).toBeNull()
    expect(parseEcoStatus({ ...base, receiving: 'yes' })).toBeNull()
    expect(parseEcoStatus({ ...base, age_s: -1 })).toBeNull()
  })

  it('판정이 나면 성공률과 나무 단계', () => {
    expect(judgementText({ ...base, eco: { state: 'positive', level: 4, rate_percent: 92, correct: 23, total: 25 } }))
      .toBe('잘 되고 있음 · 성공률 92 % · 나무 4/4단계')
    expect(judgementText({ ...base, eco: { state: 'negative', level: 2, rate_percent: 73, correct: 22, total: 30 } }))
      .toBe('개선 필요 · 성공률 73 % · 나무 2/4단계')
  })

  it('판정 전이면 이유를 고른다', () => {
    expect(judgementText({ ...base, last_received_at: null, since_reset: null })).toBe('판정 전 · 아직 받은 값 없음')
    expect(judgementText({ ...base, last_received_at: null, since_reset: null, reset_pending: true })).toBe('판정 전 · 비운 뒤 첫 값을 기다리는 중')
    expect(judgementText({ ...base, receiving: false })).toBe('판정 전 · 최근에 받지 못함 (Pi 꺼짐·연결 끊김)')
    expect(judgementText({ ...base, quality: 'camera_error', since_reset: null })).toBe('판정 전 · Pi가 셀 수 없다고 보냄 (camera_error)')
    expect(judgementText(base)).toBe('판정 전 · 비운 뒤 5건 (20건부터 판정)')
    expect(judgementText({ ...base, since_reset: { correct: 20, total: 25 } })).toBe('판정 전')   // 예: 확인 방법이 판정에 안 쓰임
  })

  it('비운 뒤 건수는 오래된 값이면 그렇다고 밝힌다', () => {
    expect(countsText(base)).toBe('확인 5건 중 맞음 3건')
    expect(countsText({ ...base, receiving: false })).toBe('확인 5건 중 맞음 3건 (마지막으로 받은 값)')
    expect(countsText({ ...base, since_reset: null })).toBe('받은 값 없음')
    expect(countsText({ ...base, since_reset: null, reset_pending: true })).toBe('비운 뒤 첫 값을 기다리는 중')
  })

  it('비움 확인 문구와 오류 문구', () => {
    expect(resetQuestion(base)).toBe('수거함을 비웠나요?\n지금까지 센 5건을 빼고 0건부터 다시 셉니다. 되돌릴 수 없습니다.')
    expect(resetQuestion(null)).toBe('수거함을 비웠나요?\n0건부터 다시 셉니다. 되돌릴 수 없습니다.')
    expect(resetErrorText('eco_state_unavailable', 503)).toContain('저장하지 못했습니다')
    expect(resetErrorText(undefined, 500)).toBe('수거함 비움을 하지 못했습니다 (500).')
  })
})
