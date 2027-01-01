// Presentation only. Keep quotes, punctuation and word order exactly as submitted.
function passageLines(content) {
  const lines = [];
  // A single quote inside a word is an apostrophe. Only paired delimiters mark speech.
  // Keep punctuation placed just outside a quote on the same line.
  const speech = /(?:“[^”]+”|"[^"]+"|«[^»]+»|‘(?:’(?=[\p{L}\p{N}])|[^’])+’(?![\p{L}\p{N}])|(?<![\p{L}\p{N}])'(?:'(?=[\p{L}\p{N}])|[^'])+'(?![\p{L}\p{N}]))[.,!?;:…]*/gu;
  function append(text, spoken) {
    if (!text.trim()) return;
    lines.push({text: text.trim(), spoken, paragraph: false});
  }
  for (const paragraph of content.split(/\r?\n\s*\r?\n/)) {
    let cursor = 0;
    const first = lines.length;
    for (const match of paragraph.matchAll(speech)) {
      append(paragraph.slice(cursor, match.index), false);
      append(match[0], true);
      cursor = match.index + match[0].length;
    }
    append(paragraph.slice(cursor), false);
    if (lines[first]) lines[first].paragraph = true;
  }
  return lines;
}

function renderPassage(container, content, mark) {
  const fragment = document.createDocumentFragment();
  for (const {text, spoken, paragraph} of passageLines(content)) {
    const line = document.createElement('span');
    line.className = 'story-line';
    if (spoken) line.classList.add('dialogue');
    if (paragraph) line.classList.add('paragraph');
    line.textContent = text;
    if (mark) mark(line);
    fragment.append(line);
  }
  container.replaceChildren(fragment);
}
