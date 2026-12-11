// Internal evidence IDs remain in the saved response and the citation data.
// Only their inline markers are removed from the reading view.
export function answerDisplay(content: string, streaming = false, sourceCount = 0): string {
  return content.split(/(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`|\$\$[\s\S]*?\$\$|\$[^$\n]+\$|\\\[[\s\S]*?\\\]|\\\([^\n]*?\\\))/g)
    .map((part, index) => {
      if (index % 2) return part;
      let text = part.replace(/[ \t]*\[{1,2}[^\[\]]*(?:chunk[-–—]|doc[-–—][a-f\d]{6})[^\[\]]*\]{1,2}/gi, "");
      text = text.replace(/(?<!!)\[(\d+)\](?![([])/g, (marker, number: string) =>
        Number(number) >= 1 && Number(number) <= sourceCount ? "" : marker);
      if (streaming) {
        text = text.replace(/\[{1,2}(?:doc[-–—]|chunk[-–—])[^\]]*$/gi, "");
      }
      return text;
    }).join("");
}
