import { describe, expect, it } from 'vitest'
import { translate } from '../../i18n/translate'
import { checkFile, formatSize, isPending, totalPages } from './format'

const en = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
  translate('en', key, params)
const ru = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
  translate('ru', key, params)
const MB = 1024 * 1024

describe('formatSize', () => {
  it('uses B, KB and MB with one decimal under 10', () => {
    expect(formatSize(512, en)).toBe('512 B')
    expect(formatSize(1536, en)).toBe('1.5 KB')
    expect(formatSize(120 * 1024, en)).toBe('120 KB')
    expect(formatSize(2.4 * MB, en)).toBe('2.4 MB')
    expect(formatSize(50 * MB, en)).toBe('50 MB')
    expect(formatSize(2 * MB, ru)).toBe('2 МБ')
  })
})

describe('checkFile', () => {
  it('accepts supported extensions in any case', () => {
    for (const name of ['a.pdf', 'B.MD', 'c.markdown', 'notes.Txt']) {
      expect(checkFile({ name, size: 10 }, MB, en)).toBeNull()
    }
  })

  it('rejects other types', () => {
    for (const name of ['a.docx', 'scan.png', 'README', 'a.pdf.exe']) {
      expect(checkFile({ name, size: 10 }, MB, en)).toEqual({ key: 'kb.upload.unsupported' })
    }
  })

  it('rejects files over the limit with the limit in the message', () => {
    const problem = checkFile({ name: 'big.pdf', size: MB + 1 }, MB, en)
    expect(problem).toEqual({ key: 'kb.upload.tooLarge', params: { size: '1 MB' } })
    expect(checkFile({ name: 'ok.pdf', size: MB }, MB, en)).toBeNull()
  })
})

describe('helpers', () => {
  it('treats waiting and processing documents as pending', () => {
    expect([isPending('uploaded'), isPending('processing'), isPending('processed'), isPending('failed')]).toEqual([
      true,
      true,
      false,
      false,
    ])
  })

  it('counts pages', () => {
    expect([totalPages(0, 25), totalPages(25, 25), totalPages(26, 25)]).toEqual([1, 1, 2])
  })
})
