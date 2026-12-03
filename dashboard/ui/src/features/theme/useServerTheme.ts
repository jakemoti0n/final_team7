import { useEffect, useState } from 'react'

const POLL_MS = 60000
const TIMEOUT_MS = 5000

/**
 * 데모 화면용: 서버의 꾸밈 설정(display.json "theme")만 받아 온다. 로봇 데이터는 계속 가상이다.
 * 처음 한 번, 그 뒤 1분마다 (운영자가 켜고 끄면 데모에도 곧 반영). 서버가 없거나 방문자 화면이 꺼져 있으면(404) 꾸밈 없음,
 * 잠깐 못 받으면 마지막 값을 그대로. enabled가 false면(실제 화면은 상태에서 이미 받는다) 부르지 않는다
 */
export function useServerTheme(enabled: boolean): string | null {
  const [theme, setTheme] = useState<string | null>(null)
  useEffect(() => {
    if (!enabled) return
    let stopped = false
    let controller: AbortController | undefined
    const load = async () => {
      controller = new AbortController()
      const abort = setTimeout(() => controller!.abort(), TIMEOUT_MS)
      try {
        const response = await fetch('/api/v1/visitor/state', { signal: controller.signal, cache: 'no-store' })
        if (response.status === 404) { if (!stopped) setTheme(null); return }
        if (!response.ok) return
        const body = await response.json() as { theme?: unknown }
        if (!stopped) setTheme(typeof body?.theme === 'string' ? body.theme : null)
      } catch {
        // 못 받으면 마지막 값을 그대로
      } finally {
        clearTimeout(abort)
      }
    }
    void load()
    const timer = setInterval(load, POLL_MS)
    return () => { stopped = true; clearInterval(timer); controller?.abort() }
  }, [enabled])
  return theme
}
