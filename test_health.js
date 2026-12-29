// Offline smoke test for the shipped inline UI and local feedback migration.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const script = require('node:fs').readFileSync('index.html','utf8').split('<script>')[1].split('</script>')[0];
new vm.Script(script);
const storage = {};
const context = vm.createContext({
  events:[{id:'current',name:'Walk',aliases:['earlier'],category:'Outdoor'}],
  feedback:{earlier:{vote:-1,hidden:true,attended:true}},
  saved:new Set(['earlier']),
  write:(k,v)=>storage[k]=v,
  today:()=>'2027-01-10',
});
const section = (a,b)=>script.slice(script.indexOf(a),script.indexOf(b,script.indexOf(a)));
vm.runInContext(section('function features','function persistFeedback')
  +section('const $=', 'function read')
  +section('function scrubHealth','function healthView'),context);
context.migrate();
assert.equal(storage.saved[0],'current');
const memory=storage['radar-feedback-v1'];
assert.equal(memory.current.vote,-1);
assert.ok(memory.current.hidden && memory.current.attended && !memory.earlier);
const render = report=>context.scrubHealth(report,(label,value)=>label+' '+value);
assert.match(render(null),/No weekly report/);
const html=render({status:'partial',scrub_date:'2027-01-03',attempt:{
  failures:1,discoveries:2,coverage:{Outdoor:2},structured:3,checked:5,pages:[{url:'<bad>',error:'TimeoutError'}]
}});
for(const expected of ['Due for refresh','New discoveries 2','Page failures 1','3 / 5','Outdoor 2','&lt;bad&gt;','TimeoutError']){
  assert.ok(html.includes(expected),expected);
}
assert.match(render({scrub_date:'2027-01-10'}),/Today/);
assert.match(html,/Retrying on the next daily scan/);
assert.match(render({status:'complete',attempt:{usable_hosts:['a','b']}}),/Usable sources 2/);

// A negative vote alone must continue hiding the migrated performance.
context.feedback.current.hidden=false;
assert.equal(context.hidden(context.events[0]),true);
const v2=render({status:'complete',attempt:{
  verified:8,discoveries:2,usable_hosts:['a','b','c','d'],assessed_hosts:['a','b','c','d','e','f'],
  checked:12,structured:4,event_data_pages:7,within_pass_duplicates:3,
  overlap:{new:2,daily_only:3,prior_only:1,daily_and_prior:2},
  page_outcomes:{unparsed:1},rejected:{'missing city':4},
  pages:[{url:'https://a.example',outcome:'unparsed',rejected:{'missing city':4}}]
}});
for(const expected of ['7 / 12','Assessable sources 6','Already known listings 6','Repeat listings merged 3','missing city 4','Coverage and extraction gaps']){
  assert.ok(v2.includes(expected),expected);
}
