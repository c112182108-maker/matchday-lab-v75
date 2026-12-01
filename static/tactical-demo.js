/* Hand-authored tactical teaching scenarios, not match tracking. Pitch coordinates 0..100. */
(()=>{"use strict";
const blue=[[7,50],[24,15],[23,37],[23,63],[24,85],[43,50],[49,25],[49,75],[68,15],[72,50],[68,85]];
const red=[[93,50],[78,15],[79,37],[79,63],[78,85],[59,50],[54,24],[54,76],[38,15],[35,50],[38,85]];
const labels=['GK','LB','CB','CB','RB','DM','CM','CM','LW','ST','RW'];
const scenes={
counter:{phases:['奪回球權','第一腳向前傳','邊路接應與中鋒插上','進入射門區'],start:[[7,50],[20,15],[19,37],[19,63],[20,85],[34,50],[36,29],[36,71],[48,15],[50,50],[48,85]],end:[[7,50],[31,15],[29,37],[29,63],[31,85],[48,50],[60,28],[56,72],[83,14],[88,48],[78,85]],opp:[[93,50],[74,15],[70,37],[70,63],[74,85],[50,50],[45,24],[45,76],[25,15],[26,50],[25,85]],redEnd:[[93,50],[84,15],[83,37],[83,63],[84,85],[68,50],[65,24],[65,76],[48,15],[48,50],[48,85]],passes:[5,6,8,9],runs:[6,8,9,10]},
press:{phases:['對方後場持球','前鋒封鎖中路','邊鋒逼搶、後腰前移','壓縮出球空間'],start:blue,end:[[7,50],[39,15],[36,37],[36,63],[39,85],[59,50],[68,30],[68,70],[86,19],[86,50],[86,81]],opp:red,redEnd:[[94,50],[85,12],[86,37],[86,63],[85,88],[72,50],[65,26],[65,74],[50,15],[48,50],[50,85]],passes:[0,2,1,2],runs:[5,6,7,8,9,10],opponentBall:true},
wide:{phases:['中場控制球權','左右拉開寬度','轉移進攻方向','邊路創造空間'],start:[[7,50],[25,25],[23,37],[23,63],[25,75],[43,50],[49,37],[49,63],[65,30],[72,50],[65,70]],end:[[7,50],[42,9],[23,37],[23,63],[42,91],[43,50],[56,28],[56,72],[81,9],[81,50],[81,91]],passes:[5,6,8,10],runs:[1,4,8,10],zone:'wide'},
narrow:{phases:['保持接應距離','中場向肋部靠攏','短傳三角配合','穿越防線'],start:blue,end:[[7,50],[30,18],[23,37],[23,63],[30,82],[48,50],[64,36],[64,64],[78,34],[86,50],[78,66]],passes:[5,6,8,9],runs:[6,7,8,9,10],zone:'narrow'},
utility:{phases:['初始右後衛','內收接應','參與中場傳導','隊友補防右路'],start:blue,end:[[7,50],[25,15],[27,37],[29,67],[48,62],[45,44],[61,28],[60,78],[77,15],[78,50],[75,85]],passes:[3,4,5,7],runs:[3,4,5,7]}
};
function mix(a,b,t){return [a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t]}
function render(canvas,key,sport,t){
 const scene=scenes[key],c=canvas.getContext('2d'),w=canvas.width,h=canvas.height,dual=sport==='basket'&&key!=='utility';
 const eased=t*t*(3-2*t),phase=Math.min(3,Math.floor(t*4));
 c.clearRect(0,0,w,h);
 const point=(x,y,pw,ph,ox,oy)=>[ox+x*pw/100,oy+y*ph/100];
 function panel(ox,oy,pw,ph,basket){
  c.save();c.translate(ox,oy);const X=x=>x*pw/100,Y=y=>y*ph/100;
  c.fillStyle=basket?'#aa7849':'#176043';c.fillRect(0,0,pw,ph);
  if(!basket)for(let i=0;i<10;i++){c.fillStyle=i%2?'#ffffff08':'#0000000c';c.fillRect(X(i*10),0,X(10),ph)}
  c.strokeStyle='#e3f3dfaa';c.lineWidth=1.5;
  c.strokeRect(X(3),Y(5),X(94),Y(90));c.beginPath();c.moveTo(X(50),Y(5));c.lineTo(X(50),Y(95));c.stroke();
  const circle=(x,y,r)=>{c.beginPath();c.arc(X(x),Y(y),r,0,Math.PI*2);c.stroke()};
  circle(50,50,ph*.12);
  for(const side of [3,97]){let left=side===3;c.strokeRect(X(left?3:83),Y(26),X(14),Y(48));c.strokeRect(X(left?3:92),Y(39),X(5),Y(22));if(!basket)c.strokeRect(X(left?0:97),Y(43),X(3),Y(14))}
  const field=(a,b)=>a.map((p,i)=>mix(p,b[i],eased));
  let A=field(scene.start,scene.end),B=field(scene.opp||red,scene.redEnd||red);
  let pass=scene.passes,run=scene.runs;
  if(basket){let ids=[5,6,7,8,9];A=ids.map(i=>A[i]);B=ids.map(i=>B[i]);pass=[0,1,3,4];run=[1,3,4]}
  if(scene.zone&&!basket){c.fillStyle='#f9d66b22';if(scene.zone==='wide'){c.fillRect(X(3),Y(5),X(94),Y(13));c.fillRect(X(3),Y(82),X(94),Y(13))}else c.fillRect(X(50),Y(26),X(44),Y(48))}
  function arrow(a,b,color,dash=[]){let [ax,ay]=[X(a[0]),Y(a[1])],[bx,by]=[X(b[0]),Y(b[1])],angle=Math.atan2(by-ay,bx-ax);if(Math.hypot(bx-ax,by-ay)<4)return;c.strokeStyle=color;c.fillStyle=color;c.lineWidth=2;c.setLineDash(dash);c.beginPath();c.moveTo(ax,ay);c.lineTo(bx,by);c.stroke();c.setLineDash([]);c.beginPath();c.moveTo(bx,by);c.lineTo(bx-7*Math.cos(angle-.5),by-7*Math.sin(angle-.5));c.lineTo(bx-7*Math.cos(angle+.5),by-7*Math.sin(angle+.5));c.fill()}
  if(!basket)run.forEach(i=>arrow(A[i],scene.end[i],'#74f2bba0',[5,4]));
  const holders=scene.opponentBall?B:A,leg=Math.min(2,Math.floor(t*3)),u=t>=1?1:t*3-leg;
  const from=holders[pass[leg]],to=holders[pass[leg+1]],ball=mix(from,to,Math.max(0,Math.min(1,(u-.15)/.7)));
  arrow(from,to,'#ffdf79',[4,3]);
  const size=Math.max(6,Math.min(12,ph*.033,pw*.023));
  function player(p,i,own){let x=X(p[0]),y=Y(p[1]);c.beginPath();c.arc(x,y,size,0,7);c.fillStyle=own?'#78bdff':'#f27981';c.fill();c.lineWidth=1.2;c.strokeStyle=own?'#dbeeff':'#ffd8dc';c.stroke();c.fillStyle='#102334';c.textAlign='center';c.textBaseline='middle';c.font='bold '+Math.max(7,size*.86)+'px system-ui';c.fillText(basket?String(i+1):(own?labels[i]:String(i+1)),x,y)}
  B.forEach((p,i)=>player(p,i,false));A.forEach((p,i)=>player(p,i,true));
  c.beginPath();c.arc(X(ball[0])+size*.7,Y(ball[1])+size*.65,Math.max(3,size*.42),0,7);c.fillStyle='#fff6c0';c.fill();c.strokeStyle='#17202c';c.stroke();c.restore();
 }
 const gap=10,top=38,pw=dual?(w-gap)/2:w,ph=h-top-10;
 c.fillStyle='#102334';c.fillRect(0,0,w,h);c.fillStyle='#e1edf8';c.font='bold 15px system-ui';c.textBaseline='middle';c.fillText('足球 · 攻擊方向 →',12,19);if(dual)c.fillText('籃球 · 概念類比 →',pw+gap+12,19);
 panel(0,top,pw,ph,false);if(dual)panel(pw+gap,top,pw,ph,true);
 return {phase:phase+1,label:scene.phases[phase],possession:scene.opponentBall?'紅隊':'藍隊'};
}
window.V77TacticalDemo={render,scenes};
})();
