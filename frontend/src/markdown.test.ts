// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { renderAnswer } from './markdown'

describe('renderAnswer', () => {
  it('turns in-range citations into buttons, including 【n】 style', () => {
    const html = renderAnswer('Use finally [1] and 【2】, not [9].', 2)
    expect(html).toContain('data-cite="1"')
    expect(html).toContain('data-cite="2"')
    expect(html).toContain('[9]')
  })
  it('strips unsafe HTML from model output', () => {
    expect(renderAnswer('<img src=x onerror="alert(1)">', 0)).not.toContain('onerror')
  })
})
