// Run with node --test web/passages.test.cjs. No DOM or external packages needed.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const source = readFileSync(require.resolve('./assets/passages.js'), 'utf8');
const passageLines = runInNewContext(source + '\npassageLines');

test('speech stays in order and carries punctuation on its line', () => {
  const lines = passageLines('I turn. “Who’s there?”, I ask.\n\n"Only me."');
  assert.deepEqual(Array.from(lines, l => [l.text, l.spoken, l.paragraph]), [
    ['I turn.', false, true],
    ['“Who’s there?”,', true, false],
    ['I ask.', false, false],
    ['"Only me."', true, true]
  ]);
});

test('single quotes can contain apostrophes', () => {
  const lines = passageLines("The guard's eyes narrow. 'Don't.' ‘I won’t.’ «Good.»");
  assert.deepEqual(Array.from(lines.filter(l => l.spoken), l => l.text),
                   ["'Don't.'", '‘I won’t.’', '«Good.»']);
});

test('unpaired quotes and ordinary apostrophes stay in narration', () => {
  const text = "It's the guards’ turn.\nI see an unfinished “message.";
  const lines = passageLines(text);
  assert.equal(lines.length, 1);
  assert.equal(lines[0].text, text);
  assert.equal(lines[0].spoken, false);
});

test('a missing closing quote cannot consume later paragraphs', () => {
  const lines = passageLines('A torn note reads "watch\r\n\r\n"Listen" he says.');
  assert.deepEqual(Array.from(lines, l => l.text), ['A torn note reads "watch', '"Listen"', 'he says.']);
  assert.equal(lines[1].spoken, true);
  assert.equal(lines[1].paragraph, true);
});
