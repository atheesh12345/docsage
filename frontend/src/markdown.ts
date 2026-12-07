import DOMPurify from 'dompurify'
import { marked } from 'marked'

/**
 * Render model output as safe HTML and turn citation markers like [2] into clickable chips.
 * Only numbers that match a retrieved source become chips, so "[0]" in code stays untouched.
 */
export function renderAnswer(markdown: string, sourceCount: number): string {
  // Some models (e.g. gpt-oss) cite with CJK lenticular brackets: 【3】 → [3]
  const normalized = markdown.replace(/【\s*(\d{1,2})\s*(?:†[^】]*)?】/g, '[$1]')
  const html = marked.parse(normalized, { async: false }) as string
  const withCites = html.replace(/\[(\d{1,2})\](?![^<]*<\/code>)/g, (match, n) => {
    const num = Number(n)
    return num >= 1 && num <= sourceCount
      ? `<button class="cite" data-cite="${num}" type="button">${num}</button>`
      : match
  })
  return DOMPurify.sanitize(withCites, { ADD_ATTR: ['data-cite'] })
}
