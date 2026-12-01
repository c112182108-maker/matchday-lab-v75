/* Hand-authored tactical teaching scenarios, not match tracking. Pitch coordinates 0..100. */
(()=>{"use strict";
const labels=['GK','LB','CB','CB','RB','DM','CM','CM','LW','ST','RW'];
function render(canvas,key,sport,t){
 const state=window.V77Coaching.sample(key,t),c=canvas.getContext('2d'),dual=sport==='basket'&&key!=='utility',stack=dual&&canvas.clientWidth<650;
 const w=canvas.clientWidth<650?720:960,h=stack?940:canvas.clientWidth<650?460:580;if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
 c.clearRect(0,0,w,h);
 
 function panel(ox,oy,pw,ph,basket){
  c.save();c.translate(ox,oy);const X=x=>x*pw/100,Y=y=>y*ph/100;
  c.fillStyle=basket?'#aa7849':'#176043';c.fillRect(0,0,pw,ph);
  if(!basket)for(let i=0;i<10;i++){c.fillStyle=i%2?'#ffffff08':'#0000000c';c.fillRect(X(i*10),0,X(10),ph)}
  c.strokeStyle='#e3f3dfaa';c.lineWidth=1.5;
  c.strokeRect(X(3),Y(5),X(94),Y(90));c.beginPath();c.moveTo(X(50),Y(5));c.lineTo(X(50),Y(95));c.stroke();
  const circle=(x,y,r)=>{c.beginPath();c.arc(X(x),Y(y),r,0,Math.PI*2);c.stroke()};
  circle(50,50,ph*.12);
  for(const side of [3,97]){let left=side===3;if(basket){c.strokeRect(X(left?3:81),Y(35),X(16),Y(30));circle(left?19:81,50,ph*.15);circle(left?8:92,50,ph*.022);c.beginPath();c.ellipse(X(left?8:92),Y(50),X(22),Y(40),0,left?-Math.PI/2:Math.PI/2,left?Math.PI/2:3*Math.PI/2);c.stroke()}else{c.strokeRect(X(left?3:83),Y(26),X(14),Y(48));c.strokeRect(X(left?3:92),Y(39),X(5),Y(22));c.strokeRect(X(left?0:97),Y(43),X(3),Y(14))}}
  let A=state.a,B=state.b,ball=state.ball;
  if(basket){let ids=[5,6,7,8,9];A=ids.map(i=>A[i]);B=ids.map(i=>B[i]);}
  if(state.zone&&!basket){c.fillStyle='#f9d66b22';if(state.zone==='wide'){c.fillRect(X(3),Y(5),X(94),Y(13));c.fillRect(X(3),Y(82),X(94),Y(13))}else c.fillRect(X(50),Y(26),X(44),Y(48))}
  function arrow(a,b,color,dash=[]){let [ax,ay]=[X(a[0]),Y(a[1])],[bx,by]=[X(b[0]),Y(b[1])],angle=Math.atan2(by-ay,bx-ax);if(Math.hypot(bx-ax,by-ay)<4)return;c.strokeStyle=color;c.fillStyle=color;c.lineWidth=2;c.setLineDash(dash);c.beginPath();c.moveTo(ax,ay);c.lineTo(bx,by);c.stroke();c.setLineDash([]);c.beginPath();c.moveTo(bx,by);c.lineTo(bx-7*Math.cos(angle-.5),by-7*Math.sin(angle-.5));c.lineTo(bx-7*Math.cos(angle+.5),by-7*Math.sin(angle+.5));c.fill()}
  if(!basket){state.focus.forEach(i=>arrow(A[i],state.targets[i],'#74f2bba0',[5,4]));state.cover.forEach(i=>{let p=A[i];c.beginPath();c.arc(X(p[0]),Y(p[1]),ph*.045,0,7);c.strokeStyle='#80dfad88';c.lineWidth=2;c.stroke()});if(state.pass)arrow(state.pass.from,state.pass.to,state.pass.kind==='turnover'?'#ff9b79':'#ffdf79',[4,3]);}
  const size=Math.max(6,Math.min(13,ph*.032,pw*.019));
  function player(p,i,own){let x=X(p[0]),y=Y(p[1]);c.beginPath();c.arc(x,y,size,0,7);c.fillStyle=own?'#78bdff':'#f27981';c.fill();c.lineWidth=1.2;c.strokeStyle=own?'#dbeeff':'#ffd8dc';c.stroke();c.fillStyle='#102334';c.textAlign='center';c.textBaseline='middle';c.font='bold '+Math.max(7,size*.86)+'px system-ui';c.fillText(basket?String(i+1):(own?labels[i]:String(i+1)),x,y)}
  B.forEach((p,i)=>player(p,i,false));A.forEach((p,i)=>player(p,i,true));
  if(!basket&&!state.active){const p=(state.holder[0]==='blue'?A:B)[state.holder[1]];c.beginPath();c.arc(X(p[0]),Y(p[1]),size+4,0,7);c.strokeStyle='#ffe28b';c.lineWidth=2;c.stroke()}
  if(!basket){c.beginPath();c.arc(X(ball[0])+(state.active?0:size*.65),Y(ball[1])+(state.active?0:size*.65),Math.max(3,size*.42),0,7);c.fillStyle='#fff6c0';c.fill();c.strokeStyle='#17202c';c.stroke()}c.restore();
 }
 const gap=14,top=44,pw=dual&&!stack?(w-gap)/2:w,ph=stack?(h-2*top-gap)/2:h-top-10;
 c.fillStyle='#102334';c.fillRect(0,0,w,h);c.fillStyle='#e1edf8';c.font='bold 19px system-ui';c.textBaseline='middle';c.fillText('足球 · 攻擊方向 →',14,22);if(dual)c.fillText('籃球 · 概念站位類比（非傳球模擬）',stack?14:pw+gap+8,stack?top+ph+gap+22:22);
 panel(0,top,pw,ph,false);if(dual)panel(stack?0:pw+gap,stack?top*2+ph+gap:top,pw,ph,true);
 return state;
}
window.V77TacticalDemo={render};
})();
