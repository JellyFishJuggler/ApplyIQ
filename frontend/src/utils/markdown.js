export function normalizeText(value) {
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) {
    return value
      .map((block) =>
        typeof block === 'object' && block !== null
          ? block.text || JSON.stringify(block)
          : String(block),
      )
      .join('');
  }
  if (typeof value === 'object' && value !== null) {
    return value.text || value.content || JSON.stringify(value);
  }
  return String(value ?? '');
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function splitTableCells(row) {
  return row
    .replace(/^\s*\||\s*\|$/g, '')
    .split('|')
    .map((cell) => cell.trim());
}

// The LLM output is escaped before any markup is added, so this renderer can
// safely feed the result into dangerouslySetInnerHTML.
export function renderMarkdown(raw) {
  const codeBlocks = [];
  const inlineCodes = [];

  let text = escapeHtml(
    String(raw ?? '').replace(
      /!\[[^\]]*\]\(\/charts\/[^)\s]*\.(?:png|jpg|svg)\)/gi,
      '',
    ),
  );

  text = text.replace(/```[^\n]*\n([\s\S]*?)```/g, (match, code) => {
    codeBlocks.push(code.replace(/\n$/, ''));
    return `\n\u0000CB${codeBlocks.length - 1}\u0000\n`;
  });

  text = text.replace(/`([^`\n]+)`/g, (match, code) => {
    inlineCodes.push(code);
    return `\u0000IC${inlineCodes.length - 1}\u0000`;
  });

  const inline = (value) =>
    value
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/__([^_]+)__/g, '<strong>$1</strong>')
      .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
      .replace(/(^|[^_])_([^_\n]+)_/g, '$1<em>$2</em>')
      .replace(/~~([^~]+)~~/g, '<del>$1</del>')
      .replace(
        /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
        '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>',
      );

  const lines = text.split('\n');
  const html = [];
  let paragraph = [];
  let listType = null;

  const flushParagraph = () => {
    if (paragraph.length) {
      html.push(`<p>${paragraph.map(inline).join('<br>')}</p>`);
      paragraph = [];
    }
  };

  const closeList = () => {
    if (listType) {
      html.push(`</${listType}>`);
      listType = null;
    }
  };

  const openList = (type) => {
    if (listType !== type) {
      closeList();
      html.push(`<${type}>`);
      listType = type;
    }
  };

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      flushParagraph();
      closeList();
      continue;
    }

    if (/^\s*\|/.test(trimmed)) {
      flushParagraph();
      closeList();
      const rows = [];
      let j = i;
      while (j < lines.length && /^\s*\|/.test(lines[j].trim())) {
        rows.push(lines[j].trim());
        j += 1;
      }
      i = j - 1;

      const isSeparator = (row) =>
        /^[\s|]*:?-+:?[\s|]*(\|[\s|]*:?-+:?[\s|]*)*$/.test(row);
      const headerCells = splitTableCells(rows[0]);
      let bodyStart = 1;
      if (rows.length > 1 && isSeparator(rows[1])) bodyStart = 2;

      html.push('<table><thead><tr>');
      for (const cell of headerCells) {
        html.push(`<th>${inline(cell)}</th>`);
      }
      html.push('</tr></thead><tbody>');
      for (let k = bodyStart; k < rows.length; k += 1) {
        const cells = splitTableCells(rows[k]);
        html.push('<tr>');
        for (const cell of cells) {
          html.push(`<td>${inline(cell)}</td>`);
        }
        html.push('</tr>');
      }
      html.push('</tbody></table>');
      continue;
    }

    const codeBlock = trimmed.match(/^\u0000CB(\d+)\u0000$/);
    if (codeBlock) {
      flushParagraph();
      closeList();
      html.push(`<pre><code>${codeBlocks[Number(codeBlock[1])]}</code></pre>`);
      continue;
    }

    const heading = trimmed.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      flushParagraph();
      closeList();
      const level = heading[1].length;
      html.push(`<h${level}>${inline(heading[2])}</h${level}>`);
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      flushParagraph();
      closeList();
      html.push('<hr>');
      continue;
    }

    const quote = trimmed.match(/^&gt;\s?(.*)$/);
    if (quote) {
      flushParagraph();
      closeList();
      html.push(`<blockquote>${inline(quote[1])}</blockquote>`);
      continue;
    }

    const unorderedItem = trimmed.match(/^[-*+]\s+(.*)$/);
    if (unorderedItem) {
      flushParagraph();
      openList('ul');
      html.push(`<li>${inline(unorderedItem[1])}</li>`);
      continue;
    }

    const orderedItem = trimmed.match(/^\d+[.)]\s+(.*)$/);
    if (orderedItem) {
      flushParagraph();
      openList('ol');
      html.push(`<li>${inline(orderedItem[1])}</li>`);
      continue;
    }

    closeList();
    paragraph.push(trimmed);
  }

  flushParagraph();
  closeList();

  return html
    .join('\n')
    .replace(/\u0000CB(\d+)\u0000/g, (match, index) => `<pre><code>${codeBlocks[Number(index)]}</code></pre>`)
    .replace(/\u0000IC(\d+)\u0000/g, (match, index) => `<code>${inlineCodes[Number(index)]}</code>`);
}
