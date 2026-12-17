let THREE;
try { THREE = await import('https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js'); }
catch (primaryError) { THREE = await import('https://unpkg.com/three@0.170.0/build/three.module.js?module'); }

const instances = new Map();
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
function roundedBox(w,h,d,r,material,x=0,y=0,z=0){
 const shape=new THREE.Shape(); const a=-w/2,b=-h/2;
 shape.moveTo(a+r,b);shape.lineTo(a+w-r,b);shape.quadraticCurveTo(a+w,b,a+w,b+r);
 shape.lineTo(a+w,b+h-r);shape.quadraticCurveTo(a+w,b+h,a+w-r,b+h);
 shape.lineTo(a+r,b+h);shape.quadraticCurveTo(a,b+h,a,b+h-r);
 shape.lineTo(a,b+r);shape.quadraticCurveTo(a,b,a+r,b);
 const geo=new THREE.ExtrudeGeometry(shape,{depth:d,bevelEnabled:true,bevelSegments:3,steps:1,bevelSize:r*.45,bevelThickness:r*.45,curveSegments:8});
 geo.translate(0,0,-d/2);const mesh=new THREE.Mesh(geo,material);mesh.position.set(x,y,z);return mesh;
}
function sphere(parent,mat,pos,scale,segments=32){const m=new THREE.Mesh(new THREE.SphereGeometry(1,segments,Math.max(16,segments/2)),mat);m.position.set(...pos);m.scale.set(...scale);parent.add(m);return m}
function capsule(parent,mat,a,b,r,radial=16){
 const start=new THREE.Vector3(...a),end=new THREE.Vector3(...b),dir=end.clone().sub(start);
 const mesh=new THREE.Mesh(new THREE.CapsuleGeometry(r,Math.max(.001,dir.length()-2*r),6,radial),mat);
 mesh.position.copy(start.add(end).multiplyScalar(.5));mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),dir.normalize());parent.add(mesh);return mesh;
}
function curve(parent,points,r,mat){
 const path=new THREE.CatmullRomCurve3(points.map(p=>new THREE.Vector3(...p)));
 const mesh=new THREE.Mesh(new THREE.TubeGeometry(path,40,r,8,false),mat);parent.add(mesh);return mesh;
}
function makeAvatar(host){
 if(instances.has(host)||host.dataset.webglFailed==='1')return;
 host.classList.add('is-loading');
 const scene=new THREE.Scene();scene.background=null;
 const camera=new THREE.PerspectiveCamera(32,1,.1,100);camera.position.set(0,.42,12.4);camera.lookAt(0,.38,0);
 const renderer=new THREE.WebGLRenderer({alpha:true,antialias:true,powerPreference:'low-power'});
 renderer.setPixelRatio(Math.min(devicePixelRatio||1,1.7));renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1.25;
 renderer.domElement.setAttribute('aria-label','Animated three-dimensional TaskFlore AI Manager');
 renderer.domElement.style.width='100%';renderer.domElement.style.height='100%';
 host.appendChild(renderer.domElement);
 host.classList.remove('is-loading','is-fallback');host.classList.add('is-webgl');
 const hemi=new THREE.HemisphereLight(0xb9d8ff,0x10133b,2.1);scene.add(hemi);
 const key=new THREE.DirectionalLight(0xffe9f2,3.1);key.position.set(-3,5,5);scene.add(key);
 const rim=new THREE.PointLight(0x168cff,38,12);rim.position.set(2,2.8,-1);scene.add(rim);
 const violet=new THREE.PointLight(0x763dff,25,10);violet.position.set(-3,1.8,1);scene.add(violet);
 const cyan=new THREE.PointLight(0x38dfff,18,8);cyan.position.set(0,-.5,3);scene.add(cyan);
 const avatar=new THREE.Group();scene.add(avatar);
 const skin=new THREE.MeshPhysicalMaterial({color:0xf2c4b8,roughness:.42,metalness:0,clearcoat:.24,clearcoatRoughness:.3});
 const skinLight=new THREE.MeshStandardMaterial({color:0xffd8cc,roughness:.38});
 const hair=new THREE.MeshPhysicalMaterial({color:0x111943,roughness:.24,metalness:.12,clearcoat:.8,clearcoatRoughness:.16});
 const hairBlue=new THREE.MeshStandardMaterial({color:0x344eaa,roughness:.27,metalness:.18});
 const blazer=new THREE.MeshPhysicalMaterial({color:0x145be2,metalness:.35,roughness:.27,clearcoat:.7,emissive:0x061c62,emissiveIntensity:.35});
 const blazerLight=new THREE.MeshStandardMaterial({color:0x52c9ff,metalness:.48,roughness:.25,emissive:0x082f85,emissiveIntensity:.35});
 const dark=new THREE.MeshStandardMaterial({color:0x101638,roughness:.35});
 const white=new THREE.MeshStandardMaterial({color:0xf6f5ff,roughness:.22});
 const iris=new THREE.MeshPhysicalMaterial({color:0x4b8fff,roughness:.16,metalness:.12,clearcoat:1});
 const black=new THREE.MeshStandardMaterial({color:0x101126,roughness:.2});
 const glow=new THREE.MeshBasicMaterial({color:0x6feaff});
 // shoulders, torso and tailored blue jacket
 avatar.add(roundedBox(2.55,1.72,.72,.28,blazer,0,.72,0));
 avatar.add(roundedBox(.83,1.5,.12,.1,dark,0,.75,.405));
 // jacket lapels
 const lapel1=roundedBox(.43,1.05,.11,.08,blazerLight,-.42,.93,.49);lapel1.rotation.z=-.24;avatar.add(lapel1);
 const lapel2=roundedBox(.43,1.05,.11,.08,blazerLight,.42,.93,.49);lapel2.rotation.z=.24;avatar.add(lapel2);
 // neck
 capsule(avatar,skin,[0,1.4,0],[0,2.03,0],.24);
 // head shape
 const head=new THREE.Group();head.position.set(0,2.55,.02);avatar.add(head);
 sphere(head,skin,[0,0,0],[.73,.91,.59],48);
 // ears
 sphere(head,skin,[-.72,-.02,0],[.16,.25,.13]);sphere(head,skin,[.72,-.02,0],[.16,.25,.13]);
 // hair back mass and crown
 sphere(head,hair,[0,.43,-.12],[.79,.77,.64],48);
 // side locks, softly waved
 for(const side of [-1,1]){
  const lock=sphere(head,hair,[side*.67,-.22,.02],[.23,.67,.28],32);lock.rotation.z=side*-.12;
  const strand=sphere(head,hairBlue,[side*.72,-.18,.245],[.09,.43,.045],24);strand.rotation.z=side*-.12;
  // ear-side curled tips
  const tip=sphere(head,hair,[side*.57,-.68,.12],[.22,.23,.22],24);tip.rotation.z=side*.5;
 }
 // front hair fringe: layered curved locks
 const fringe=sphere(head,hair,[.03,.48,.48],[.72,.38,.22],40);fringe.rotation.z=-.13;
 const bang1=sphere(head,hairBlue,[-.31,.34,.57],[.26,.42,.11],32);bang1.rotation.z=-.42;
 const bang2=sphere(head,hair,[.18,.45,.59],[.22,.42,.12],32);bang2.rotation.z=.23;
 const bang3=sphere(head,hairBlue,[.48,.25,.49],[.18,.37,.1],28);bang3.rotation.z=.5;
 // hair highlight strands
 for(let i=0;i<5;i++){curve(head,[[ -.52+i*.18,.77,.58],[-.4+i*.2,.92,.57],[-.18+i*.2,1.02-i*.025,.43]],.012,i%2?hairBlue:glow).material=i===2?new THREE.MeshBasicMaterial({color:0x527dff,transparent:true,opacity:.45}):hairBlue;}
 // eyes, eye whites, irises, pupils, catchlights and brows
 const blinkGroups=[];
 for(const side of [-1,1]){
  const eye=new THREE.Group();eye.position.set(side*.29,.02,.535);head.add(eye);blinkGroups.push(eye);
  sphere(eye,white,[0,0,0],[.205,.145,.07],32);
  sphere(eye,iris,[0,-.005,.055],[.105,.12,.055],32);
  sphere(eye,black,[0,-.005,.092],[.052,.076,.025],24);
  sphere(eye,new THREE.MeshBasicMaterial({color:0xffffff}),[-.027,.044,.116],[.027,.027,.012],16);
  curve(eye,[[-.2,.035,.005],[-.12,.15,.02],[0,.17,.02],[.13,.13,.02],[.2,.035,.005]],.025,hair);
  curve(eye,[[-.15,.22,.01],[-.02,.26,.02],[.12,.23,.01]],.028,hair);
 }
 // nose and smiling mouth
 sphere(head,skinLight,[0,-.19,.58],[.09,.17,.09],24);
 sphere(head,skin,[0,-.28,.62],[.11,.055,.07],20);
 const mouth=new THREE.Group();mouth.position.set(0,-.48,.555);head.add(mouth);
 curve(mouth,[[-.18,.015,0],[-.1,-.035,.015],[0,-.05,.02],[.1,-.035,.015],[.18,.015,0]],.025,new THREE.MeshStandardMaterial({color:0x9d4565,roughness:.4}));
 sphere(mouth,new THREE.MeshBasicMaterial({color:0xffe6e8}),[0,-.005,.025],[.115,.018,.01],20);
 // smile cheeks
 for(const side of [-1,1])sphere(head,new THREE.MeshBasicMaterial({color:0xff8ca8,transparent:true,opacity:.17}),[side*.43,-.29,.48],[.13,.075,.025],20);
 // raised arm with open hand (left side from viewer)
 capsule(avatar,blazer,[-1.03,1.28,0],[-1.55,1.82,.08],.19);
 capsule(avatar,blazer,[-1.55,1.82,.08],[-1.76,2.05,.12],.16);
 const hand=sphere(avatar,skin,[-1.86,2.13,.18],[.28,.16,.12],28);hand.rotation.z=-.22;
 for(let i=0;i<4;i++)capsule(avatar,skin,[-2.02,2.16+i*.035,.18],[-2.2,2.2+i*.07,.16],.045);
 // other arm relaxed
 capsule(avatar,blazer,[1.03,1.25,0],[1.28,.55,.08],.2);
 capsule(avatar,skin,[1.28,.55,.08],[1.15,.27,.17],.15);
 // tailored trousers and full-length legs — one complete standing character
 const trousers=new THREE.MeshPhysicalMaterial({color:0x101b45,metalness:.24,roughness:.32,clearcoat:.42,emissive:0x071c55,emissiveIntensity:.28});
 const trouserEdge=new THREE.MeshBasicMaterial({color:0x36cfff,transparent:true,opacity:.72});
 avatar.add(roundedBox(1.52,.72,.7,.22,trousers,0,-.28,.01));
 for(const side of [-1,1]){
  const hipX=side*.39;
  capsule(avatar,trousers,[hipX,-.42,.02],[side*.43,-1.28,.03],.285,24);
  capsule(avatar,trousers,[side*.43,-1.25,.03],[side*.46,-2.02,.07],.215,24);
  curve(avatar,[[side*.43,-.72,.25],[side*.43,-1.15,.25],[side*.46,-1.62,.24],[side*.46,-1.96,.22]],.012,trouserEdge);
  const shoe=roundedBox(.58,.27,.92,.13,new THREE.MeshPhysicalMaterial({color:0x101b39,metalness:.55,roughness:.23,clearcoat:1,emissive:0x06265c,emissiveIntensity:.5}),side*.46,-2.13,.19);
  shoe.rotation.x=-.04;avatar.add(shoe);
  const sole=roundedBox(.59,.055,.94,.025,glow,side*.46,-2.27,.2);avatar.add(sole);
 }
 // lapel flower emblem
 const emblem=new THREE.Group();emblem.position.set(.68,.92,.57);avatar.add(emblem);
 for(let i=0;i<5;i++){const petal=sphere(emblem,glow,[Math.cos(i*Math.PI*2/5)*.09,Math.sin(i*Math.PI*2/5)*.09,0],[.055,.085,.025],16);petal.rotation.z=i*Math.PI*2/5;}
 sphere(emblem,new THREE.MeshBasicMaterial({color:0xffffff}),[0,0,.025],[.035,.035,.025],16);
 // floating holographic rings beneath character
 const ringMat=new THREE.MeshBasicMaterial({color:0x168bff,transparent:true,opacity:.7});
 for(let i=0;i<3;i++){const ring=new THREE.Mesh(new THREE.TorusGeometry(1.55+i*.19,.012,8,100),ringMat);ring.rotation.x=Math.PI/2;ring.position.y=-.2-i*.05;ring.scale.set(1,.38,1);avatar.add(ring);}
 avatar.scale.setScalar(.94);avatar.position.y=-.5;
 const resize=()=>{const w=Math.max(1,host.clientWidth),h=Math.max(1,host.clientHeight);renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();};
 const ro=new ResizeObserver(resize);ro.observe(host);resize();
 let frame=0,raf=0,visible=true,last=0,staticRendered=false;
 const tick=(now)=>{raf=requestAnimationFrame(tick);if(!visible)return;if(reducedMotion){if(!staticRendered){renderer.render(scene,camera);staticRendered=true}return}if(now-last<32)return;last=now;frame+=.032;
  const mode=host.dataset.state||'idle';
  if(!reducedMotion){avatar.position.y=-.5+Math.sin(frame*(mode==='listening'?1.5:1.15))*(mode==='listening'?.025:.035);avatar.rotation.y=Math.sin(frame*.42)*.035;head.rotation.y=Math.sin(frame*.65)*.045;head.rotation.z=mode==='listening'?.055+Math.sin(frame*.9)*.025:Math.sin(frame*.8)*.018;
   const blink=Math.sin(frame*.72)>0.995;blinkGroups.forEach(g=>g.scale.y=blink ? .12 : 1);
   mouth.scale.y=mode==='speaking' ? (.8+Math.abs(Math.sin(frame*10))*.9) : 1;
  }
  renderer.render(scene,camera);
 };
 const io=new IntersectionObserver(es=>{visible=es[0]?.isIntersecting??true});io.observe(host);
 raf=requestAnimationFrame(tick);
 const dispose=()=>{cancelAnimationFrame(raf);ro.disconnect();io.disconnect();scene.traverse(o=>{o.geometry?.dispose();if(o.material){if(Array.isArray(o.material))o.material.forEach(m=>m.dispose());else o.material.dispose();}});renderer.dispose();renderer.domElement.remove();host.classList.remove('is-webgl','is-loading');instances.delete(host);};
 renderer.domElement.addEventListener('webglcontextlost',event=>{event.preventDefault();host.dataset.webglFailed='1';dispose();host.classList.add('is-fallback')},{once:true});
 instances.set(host,{dispose});
}
function scan(root=document){root.querySelectorAll?.('[data-tf-avatar]').forEach(host=>{try{makeAvatar(host)}catch(error){console.warn('TaskFlore 3D Manager unavailable; retaining the holographic image fallback.',error);host.dataset.webglFailed='1';host.classList.remove('is-loading','is-webgl');host.classList.add('is-fallback');if(!host.querySelector('.tf-avatar-error')){const notice=document.createElement('span');notice.className='tf-avatar-error';notice.textContent='Animated 3D unavailable; showing the holographic image.';host.appendChild(notice)}}})}
scan();new MutationObserver(()=>{for(const [node,instance] of instances){if(!node.isConnected)instance.dispose();}scan();}).observe(document.documentElement,{childList:true,subtree:true});
