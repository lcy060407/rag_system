// Preserve code examples while accepting the TeX delimiters used by models.
export function normalizeMath(content: string): string {
  return content.split(/(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`)/g)
    .map((part, index) => index % 2 ? part : part
      .replace(/\\\[([\s\S]*?)\\\]/g, (_, math: string) => `\n\n$$\n${math.trim()}\n$$\n\n`)
      .replace(/\\\(([^\n]*?)\\\)/g, (_, math: string) => `$${math.trim()}$`)
      .replace(/\$\$([^\n]+?)\$\$/g, (_, math: string) => `\n\n$$\n${math.trim()}\n$$\n\n`))
    .join("");
}
