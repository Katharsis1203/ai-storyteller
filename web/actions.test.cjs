const {test} = require('node:test');
const assert = require('node:assert/strict');
const {passageMatcher, availableEntities, queueProblem} = require('./assets/actions');

const book = {
  entities: {
    bar: {terms:['bar','rusted iron bar'], roles:['look','force']},
    door: {terms:['door'], roles:['force']},
    pry: {terms:['door'], roles:['use']},
    brick: {terms:['brick'], roles:['pickup']},
    rat: {terms:['rat'], roles:['person']}
  },
  actions: {
    pickup:{fields:[{key:'target',role:'pickup'}]},
    throw:{fields:[{key:'item',role:'held'}, {key:'target',role:'force'}]},
    move:{fields:[]}
  }
};

test('prefer whole, longest phrases and preserve the exact passage text', () => {
  const match = passageMatcher(book.entities);
  const text = '“A grate, a RAT, a barrier and a Rusted Iron Bar.”';
  const hits = match(text);
  assert.deepEqual(hits.map(m => m.text), ['RAT','Rusted Iron Bar']);
  for (const m of hits) assert.equal(text.slice(m.start, m.start+m.text.length),m.text);
  assert.deepEqual(match('Door')[0].tokens, ['door','pry']);
  assert.deepEqual(passageMatcher({})('door'),[]);
});

test('narrative names are literal text, including punctuation', () => {
  const match = passageMatcher({one:{terms:['cup (old)','a+b']}});
  assert.deepEqual(match('cup (old), aaab, a+b!').map(m => m.text),['cup (old)','a+b']);
});

test('a later throw can use a pickup and reordering it invalidates the dependency', () => {
  for (const target of ['brick','text:wooden bowl']) {
    const pickup = {type:'pickup',fields:{target}};
    const cast = {type:'throw',fields:{item:target,target:'door'}};
    assert.equal(queueProblem(book,[pickup,cast]),'');
    assert.match(queueProblem(book,[cast,pickup]),/pickup/);
    assert.match(queueProblem(book,[pickup,cast,cast]),/step 3/);
    assert.equal(availableEntities(book,[pickup])[target].roles.has('held'),true);
    assert.equal(availableEntities(book,[pickup,cast])[target].roles.has('held'),false);
  }
  assert.deepEqual(book.entities.brick.roles,['pickup']);
});

test('travel ends the current queue', () => {
  const move = {type:'move',fields:{}};
  assert.match(queueProblem(book,[move,move]), /end/);
  assert.equal(queueProblem(book,[move]),'');
});
