function databaseModel(data,d3){
 const features=data.neighborhoods.map(n=>({type:'Feature',geometry:n.geometry,properties:{id:n.id,name:n.name,borough:n.borough,area_km2:Number(n.area_km2)}}));
 for(const f of features)if(d3.geoArea(f)>2*Math.PI)f.geometry.coordinates.forEach(p=>p.forEach(r=>r.reverse()));
 const areas=features.map(f=>({id:f.properties.id,name:f.properties.name,borough:f.properties.borough,km2:f.properties.area_km2,feature:f,center:d3.geoCentroid(f),empty:false}));
 const byId=new Map(areas.map(a=>[a.id,a])),quarters=data.snapshots.map(s=>s.date),snapshots=new Map(data.snapshots.map(s=>[s.date,s]));
 const metrics=new Map(data.metrics.map(r=>[[r.date,r.id,r.room_type].join('|'),r]));
 const edges=new Map(areas.map(a=>[a.id,[]]));
 for(const e of data.adjacency){edges.get(e.id)?.push({id:e.neighbor_id,length:Number(e.shared_meters)});edges.get(e.neighbor_id)?.push({id:e.id,length:Number(e.shared_meters)});}
 function neighbors(id){return (edges.get(id)||[]).slice().sort((a,b)=>b.length-a.length||a.id.localeCompare(b.id));}
 const number=v=>v==null?null:Number(v);
 function datum(a,s,i=s.period){const r=metrics.get([quarters[i],a.id,s.room==='private'?'Private room':'Entire home/apt'].join('|'));return{count:Number(r?.listing_count||0),priced:Number(r?.priced_count||0),density:r?number(r.listings_per_km2):a.km2>=.05?0:null,median:number(r?.median_nightly_price),low:number(r?.price_p25),high:number(r?.price_p75)};}
 const colors=['#2F7A57','#C98A1B','#5B7BA6','#8C5A84'];/* holiday: pine, gold, winter blue, plum */
 function comparisons(s){return [{area:byId.get(s.selected),selected:true,color:'var(--re-sel)'},...neighbors(s.selected).slice(0,4).map((e,i)=>({area:byId.get(e.id),selected:false,color:colors[i]}))];}
 function dateLabel(date){return snapshots.get(date)?.date_basis==='inferred'?'Mar 2023 (date inferred)':date;}
 function residential(s){const a=byId.get(s.selected),end=quarters[s.period].slice(0,7)+'-01';return data.residential.filter(r=>r.borough===a.borough&&r.month<end).map(r=>({date:r.month,value:number(r.median_asking_rent),dateLabel:r.month.slice(0,7)}));}
 return{geo:{type:'FeatureCollection',features},areas,byId,quarters,datum,neighbors,comparisons,dateLabel,residential};
}
function drawHistory(config){
 const {host,series,measure}=config;host.replaceChildren();
 const width=Math.max(260,host.clientWidth-12),height=285,margin={left:62,right:18,top:20,bottom:42};
 const svg=d3.select(host).append('svg').attr('viewBox',`0 0 ${width} ${height}`).attr('width','100%').attr('height',height).attr('role','img').attr('aria-label',(measure==='price'?'Median nightly asking price':measure==='count'?'Advertised listing count':'Residential monthly asking rent')+' by observation date');
 const all=series.flatMap(s=>s.rows),good=all.filter(r=>r.value!=null),format=v=>(measure==='count'?'':'$')+Math.round(v).toLocaleString('en-US');
 if(!all.length||!good.length){svg.append('text').attr('x',width/2).attr('y',height/2).attr('text-anchor','middle').attr('fill','currentColor').attr('font-size',12).text('No observations available for this selection.');return;}
 let domain=d3.extent(all,r=>new Date(r.date+'T00:00:00Z'));if(+domain[0]===+domain[1])domain=[new Date(+domain[0]-86400000*30),new Date(+domain[1]+86400000*30)];
 const x=d3.scaleUtc().domain(domain).range([margin.left,width-margin.right]),y=d3.scaleLinear().domain([0,d3.max(good,r=>r.value)*1.15||1]).nice().range([height-margin.bottom,margin.top]);
 svg.append('g').attr('class','re-grid').attr('transform',`translate(${margin.left},0)`).call(d3.axisLeft(y).ticks(4).tickSize(-(width-margin.left-margin.right)).tickFormat('')).attr('opacity',.12);
 svg.append('g').attr('transform',`translate(0,${height-margin.bottom})`).call(d3.axisBottom(x).ticks(Math.max(2,Math.floor(width/120))).tickFormat(d3.utcFormat('%b %Y')));
 const yAxis=d3.axisLeft(y).ticks(4).tickFormat(v=>(measure==='count'?'':'$')+d3.format('~s')(v));if(measure==='count')yAxis.tickValues(y.ticks(4).filter(Number.isInteger));
 svg.append('g').attr('transform',`translate(${margin.left},0)`).call(yAxis);
 const timestamp=r=>new Date(r.date+'T00:00:00Z'),gap=183*86400000;
 for(const s of [...series].sort((a,b)=>Number(a.selected)-Number(b.selected))){
  const g=svg.append('g').attr('data-series',s.area.id),segments=[];let segment=[],last=null;
  for(const r of s.rows){if(r.value==null||(last&&+timestamp(r)-last>gap)){if(segment.length)segments.push(segment);segment=[];}if(r.value!=null)segment.push(r);last=+timestamp(r);}if(segment.length)segments.push(segment);
  for(const part of segments)g.append('path').datum(part).attr('fill','none').attr('stroke',s.color).attr('stroke-width',s.selected?3:1.5).attr('stroke-opacity',s.selected?1:.75).attr('d',d3.line().x(r=>x(timestamp(r))).y(r=>y(r.value))).style('cursor',config.onSelect?'pointer':null).on('pointerenter',()=>config.onHover?.(s.area.id)).on('pointerleave',()=>config.onHover?.(null)).on('click',()=>config.onSelect?.(s.area.id));
  function description(r){return `${s.area.name} · ${r.dateLabel||r.date} · ${format(r.value)}${measure==='price'?' / night':measure==='rent'?' / month':' listings'}${r.priced!=null?' · '+r.priced.toLocaleString()+' priced of '+r.count.toLocaleString()+' listings':''}`;}
  const points=g.selectAll('circle').data(s.rows.filter(r=>r.value!=null)).join('circle').attr('cx',r=>x(timestamp(r))).attr('cy',r=>y(r.value)).attr('r',s.selected?4:3).attr('fill',s.color).attr('stroke','var(--re-panel)').attr('stroke-width',1).attr('tabindex',config.onSelect?0:null).attr('role',config.onSelect?'button':null).attr('aria-label',r=>description(r)+(config.onSelect?'; select neighborhood':''));
  points.on('pointerenter',(_,r)=>{config.onHover?.(s.area.id);config.onReadout?.(description(r));}).on('pointerleave',()=>config.onHover?.(null)).on('focus',(_,r)=>{config.onHover?.(s.area.id);config.onReadout?.(description(r));}).on('blur',()=>config.onHover?.(null)).on('click',()=>config.onSelect?.(s.area.id)).on('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();config.onSelect?.(s.area.id);}}).append('title').text(description);
 }
 if(!series[0].rows.some(r=>r.value!=null))svg.append('text').attr('x',margin.left+5).attr('y',12).attr('fill','currentColor').attr('font-size',10).text('Selected area: insufficient data; showing neighbors.');
}
