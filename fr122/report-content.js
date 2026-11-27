const report_sections = [
  ["overview", "总览"], ["initial", "初选与首次校核"], ["baseline", "基准调整"],
  ["opt", "优化记录"], ["final", "最终方案"], ["rules", "规范与说明"],
];

function create_report(main, d) {
  const value = (n, p=3) => n == null ? "—" : Number(n).toFixed(p);
  const esc = x => String(x ?? "—").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"})[c]);
  const num = (x,p=3) => ({text:value(x,p),num:true});
  const ratio = (x,p=5) => ({text:value(x,p),num:true,bad:x>1+1e-12});
  const pair = (x,p=3) => x.map(v=>value(v,p)).join(" / ");
  const names = failures => failures.map(k=>d.labels[k]).join("、") || "通过";
  const status = (ok,text) => '<span class="'+(ok?"ok":"fail")+'">'+esc(text ?? (ok?"通过":"超限"))+"</span>";
  const section_keys = [["gross","毛面积 Aᵍ（m²）"],["effective","有效面积 A（m²）"],["zn","中和轴 Zₙ（m）"],
                        ["i","惯性矩 I（m⁴）"],["wd","甲板侧 Wd（m³）"],["wb","船底 Wb（m³）"],["s","静矩 S（m³）"]];

  function table(headers, rows) {
    return '<div class="table-wrap"><table><thead><tr>'+headers.map(s=>'<th scope="col">'+esc(s)+"</th>").join("")+
      "</tr></thead><tbody>"+rows.map(row=>"<tr>"+row.map(c=>{
        if (c && c.html) return "<td>"+c.html+"</td>";
        if (c && c.num) return '<td class="num'+(c.bad?" fail":"")+'">'+esc(c.text)+"</td>";
        return "<td>"+esc(c)+"</td>";
      }).join("")+"</tr>").join("")+"</tbody></table></div>";
  }
  function card(title, html) {
    return '<section class="card"><h2>'+esc(title)+'</h2>'+html+'</section>';
  }
  function details(title, html, open=false) {
    return "<details"+(open?" open":"")+"><summary>"+esc(title)+"</summary>"+html+"</details>";
  }
  function labels() {
    return Object.keys(d.labels);
  }
  function checks(data) {
    return table(["校核项","最大利用比","判定"],labels().map(k=>d.unavailable_checks?.includes(k)
      ? [d.labels[k],"—","不适用"]
      : [d.labels[k],ratio(data.ratios[k],8),{html:status(!data.failed.includes(k))}]));
  }
  function geometry(data) {
    const options = [["initial","初选"],["baseline","可行基准"],["final","最终"]].filter(([key])=>d[key]);
    return card("横剖面模型",
      '<div class="toolbar"><label for="shape-stage">尺寸版本</label><select id="shape-stage">'+
      options.map(([k,label])=>'<option value="'+k+'"'+(data===d[k]?" selected":"")+'>'+label+'</option>').join("")+
      '</select></div><div class="drawing"><canvas id="section" class="chart" aria-label="Fr122 对称横剖面"></canvas>'+
      '<aside class="annotation"><div class="muted">指向构件查看尺寸</div><p id="section-pick">强力甲板、双舷侧、双层底以及纵骨按安装坐标绘制。</p>'+
        '<div><i class="swatch" style="color:#29485b"></i>总纵有效板段</div>'+
        '<div><i class="swatch" style="color:#8597a6"></i>仅计几何面积</div>'+
        '<div><i class="swatch" style="color:#0e8275"></i>纵骨</div>'+
        '<div><i class="swatch" style="color:#a76328"></i>中和轴</div></aside></div>'+
      '<p class="muted">坐标单位为 m。板线表示型线，线宽随实选厚度变化。骨材按高度和安装方向绘制。</p>');
  }
  function draw_section(initial) {
    const canvas = main.querySelector("#section");
    const picker = main.querySelector("#section-pick");
    const selector = main.querySelector("#shape-stage");
    let selected = selector.value, paths = [], active = "";
    const ctx = canvas.getContext("2d");
    const measure = () => {
      const box = canvas.getBoundingClientRect(), scale = window.devicePixelRatio || 1;
      canvas.width = Math.round(box.width*scale);
      canvas.height = Math.round(box.height*scale);
      ctx.setTransform(scale,0,0,scale,0,0);
      return [box.width,box.height];
    };
    const render = () => {
      if (!canvas.isConnected) return;
      const state = d[selected] || initial, [w,h] = measure(), pad = w<480?25:42;
      const zoom = Math.min((w-2*pad)/31,(h-2*pad)/17.8), cx=w/2, cy=h-pad;
      const pt = (y,z) => [cx+y*zoom,cy-z*zoom];
      paths = [];
      function line(points,color,width,dash=[]) {
        ctx.strokeStyle=color; ctx.lineWidth=width; ctx.setLineDash(dash);
        ctx.beginPath(); points.forEach(([y,z],i)=>(i?ctx.lineTo(...pt(y,z)):ctx.moveTo(...pt(y,z))));
        ctx.stroke(); ctx.setLineDash([]);
      }
      function member(points,key,desc,color,width,dash=[]) {
        line(points,color,key===active?width+2:width,dash);
        paths.push({points:points.map(p=>pt(...p)),key,desc});
      }
      ctx.clearRect(0,0,w,h);
      ctx.fillStyle="#52717e"; ctx.font="11px Microsoft YaHei, sans-serif"; ctx.textAlign="left";
      for(let z=0;z<=16;z+=2) {
        line([[-15.2,z],[15.2,z]],"#e0eaec",1);
        if(w>460) ctx.fillText(String(z),...pt(-15.8,z));
      }
      for(let y=-14;y<=14;y+=2) {
        line([[y,-.20],[y,17.3]],"#e0eaec",1);
        if(w>460) ctx.fillText(String(y),...pt(y-.24,-.75));
      }
      line([[0,-.15],[0,17.2]],"#8ca0ab",1,[4,4]);
      line([[-15,state.section.zn],[15,state.section.zn]],"#a76328",1.2,[6,4]);
      ctx.fillStyle="#9d391f";
      ctx.fillText("Zₙ "+value(state.section.zn)+" m",...pt(-14.8,state.section.zn+.34));
      d.model.plates.forEach((p,i)=>{
        let edge = [[p.y1,p.z1],[p.y2,p.z2]];
        if(p.id.startsWith("BG")) {
          const r=d.model.radius, split=1.1/r, start=p.id==="BG-01"?0:split, end=p.id==="BG-01"?split:Math.PI/2;
          edge = Array.from({length:17},(_,j)=>{
            const a=start+(end-start)*j/16; return [d.model.b/2-r+r*Math.sin(a),r-r*Math.cos(a)];
          });
          if(p.id==="BG-01") edge.unshift([p.y1,p.z1]); else edge.push([p.y2,p.z2]);
        }
        const info=state.plate[i], tip=p.id+" "+p.name+" · t = "+value(info.t,1)+" mm · "+info.rule;
        for(const sign of p.count===1?[1]:[1,-1]){
          member(edge.map(([y,z])=>[sign*y,z]),p.id,tip,p.effective?"#29485b":"#8597a6",
                 1.3+Math.min(1.7,info.t/24),p.effective?[]:[5,3]);
        }
      });
      d.model.bones.forEach((b,i)=>{
        const p=state.bone[i], length=p.depth/1000;
        const dy = b.direction==="向内舷" ? -1 : (b.direction==="向外舷" ? 1 : Math.sqrt(Math.max(0,1-b.cz*b.cz)));
        for(const sign of [1,-1]){
          const y=sign*b.y,z=b.z,tip=[y+sign*length*dy,z+length*b.cz];
          member([[y,z],tip],b.id,b.id+" · "+p.spec+" · 带板 W = "+value(p.w,2)+" cm³","#0e8275",2);
        }
      });
    };
    selector.addEventListener("change",()=>{
      selected=selector.value;active="";picker.textContent="指向或点击板段和纵骨查看该版本尺寸。";render();
    });
    function pick(event) {
      const {left,top}=canvas.getBoundingClientRect();const x=event.clientX-left,y=event.clientY-top;
      let best=null, distance=9;
      for(const path of paths) {
        for(let i=1;i<path.points.length;i++) {
          const [x0,y0]=path.points[i-1], [dx,dy]=[path.points[i][0]-x0,path.points[i][1]-y0];
          const a=Math.max(0,Math.min(1,((x-x0)*dx+(y-y0)*dy)/(dx*dx+dy*dy)));
          const dst=Math.hypot(x-x0-a*dx,y-y0-a*dy);
          if(dst<distance){best=path;distance=dst;}
        }
      }
      if(best && best.key!==active){active=best.key;picker.textContent=best.desc;render();}
    }
    canvas.addEventListener("pointermove",pick);
    canvas.addEventListener("click",pick);
    const observer = new ResizeObserver(render);
    observer.observe(canvas);
    return () => observer.disconnect();
  }
  function input_table() {
    const u=d.inputs,l=d.loads;
    return table(["条件","数值","单位"],[
      ["设计船长 L",num(u.L,2),"m"],["结构吃水 d",num(u.d,2),"m"],
      ["型宽 B × 型深 D",value(d.model.b,2)+" × "+value(d.model.depth,2),"m"],
      ["Fr122 位置 x / L",num(l.xl,5),"—"],["波浪系数 C",num(l.c,6),"—"],
      ["M / F₁ / F₂",value(l.factor_m,4)+" / "+pair(l.factor_f,4),"—"],
      ["甲板计算压头 / 外板附加压头 h₁ / h₂",pair([l.h_deck,l.h1,l.h2],4),"m"],
      ["双层底计算高度",num(l.h_db,1),"mm"]
    ])+'<h3>总纵载荷</h3>'+table(["方向","题给静水","规范波浪","合成","单位"],[
      ["中拱弯矩",num(u.Msh,1),num(l.wave_m[0],2),num(l.m[0],2),"kN·m"],
      ["中垂弯矩",num(u.Mss,1),num(l.wave_m[1],2),num(l.m[1],2),"kN·m"],
      ["正剪力",num(u.Nsh,1),num(l.wave_f[0],2),num(l.f[0],2),"kN"],
      ["负剪力",num(u.Nss,1),num(l.wave_f[1],2),num(l.f[1],2),"kN"]]);
  }
  function layout_table() {
    const keys = { dy:"横向偏移", dz:"竖向偏移", offset:"沿板偏移", s:"间距", be:"带板宽度", span:"跨距" };
    const entries = [...Object.entries(d.layout.plates ?? {}), ...Object.entries(d.layout.bones ?? {})];
    const rows = entries.map(([id, fields]) => [id, Object.entries(fields).map(([key, val]) =>
      key === "enabled" ? "停用" : keys[key]+" "+val+" m").join("、")]);
    for (const [group, type] of Object.entries(d.layout.profiles ?? {})) {
      rows.push([group, type === "T" ? "焊接 T 型" : "球扁钢"]);
    }
    return table(["构件或规格组","相对基准的设置"],rows);
  }
  function stage_summary(a) {
    return "<p>"+status(a.accept,names(a.failed))+"</p>"+table(["剖面属性","结果","规范下限"],section_keys.map(([k,label])=>[
      label,num(a.section[k],6),k==="wd"||k==="wb"?num(d.loads.w_min,6):k==="i"?num(d.loads.i_min,6):"—"]))+
      "<h3>总纵强度</h3>"+table(["项目","中拱 / 正剪","中垂 / 负剪","许用应力"],[
        ["计算许用静水弯矩（kN·m）",...a.m_static.map(v=>num(v,2)),"—"],
        ["计算许用静水剪力（kN）",...a.f_static.map(v=>num(v,2)),"—"],
        ["甲板侧弯曲应力（MPa）",...a.sigma_d.map(v=>num(v,2)),num(d.loads.sigma,2)],
        ["船底弯曲应力（MPa）",...a.sigma_b.map(v=>num(v,2)),num(d.loads.sigma,2)],
        ["中和轴处内外壳名义剪应力（MPa）",...a.tau_na.map(v=>num(v,2)),num(d.loads.tau,2)]])+
      '<p class="muted">中和轴经过 '+esc(a.na_names.join("、"))+'，规范有效剪切厚度 δ₁ = '+value(a.delta,2)+' mm。</p>'+
      "<h3>约束汇总</h3>"+checks(a);
  }
  function construction(a, open=false) {
    const plate = table(["板段","构件","数量","展开长 m","纵向跨距 m","厚度下限 mm","实选 mm","净厚 mm","毛面积 m²","形心 m","有效","控制条款","材料级别 / 钢级"],
      a.plate.map((b,i)=>{const p=d.model.plates[i];return [p.id,p.name,p.count,num(p.length),num(p.span,2),num(b.min,4),num(b.t,1),
        num(b.net,3),num(b.area,6),num(b.z),p.effective?"是":"—",b.rule,b.grade];}));
    const bones = table(["纵骨","所属板","分组","数量","实选规格 mm","跨距 m","带板宽 m","裸面积 mm²","W 要求 / 实选 cm³","I 要求 / 实选 cm⁴","W 控制条款"],
      a.bone.map((b,i)=>{const p=d.model.bones[i];return [p.id,p.plate,p.group,p.count,b.spec,num(p.span,2),num(p.be),
        num(b.bare,1),pair([b.w_min,b.w],2),pair([b.i_min,b.i],2),b.rule];}));
    const extra=table(["位置","实选 T 型材","要求 W cm³","采用 W cm³","端部放大尺寸下限 mm"],
      a.transverse.map(b=>[b.name,b.spec,num(b.need,2),num(b.w,2),num(b.ends,1)]))+
      (a.coaming ? '<p>围板上缘扶强材净模数要求 / 采用 '+pair(a.coaming,2)+' cm³。</p>' : '')+
      table(["外侧纵骨","内侧纵骨","净宽 mm","限值 mm"],a.clearance.map(x=>[x.outer,x.inner,num(x.width,2),num(d.loads.clear_min,0)]));
    return details("板材构件表",plate,open)+details("纵骨构件表与局部计算",bones,open)+details("箱桁横骨、围板和双壳通道",extra);
  }
  function stability(a) {
    const p = table(["板段","工作压应力 MPa 中拱 / 中垂","临界压应力 MPa 中拱 / 中垂","最大压屈比",
      "屈曲剪应力限值 MPa","最大剪屈比","剪切控制高程 m"],
      a.plate.map((p,i)=>[d.model.plates[i].id,pair(p.compress,2),pair(p.cr,2),ratio(Math.max(...p.buck),7),
        p.shear_band<0?"—":num(p.tau_crit,2),p.shear_band<0?"—":ratio(Math.max(...p.shear),7),
        p.shear_band<0?"—":num(a.bands[p.shear_band].z,4)]));
    const shear = table(["区间高程 m","控制高程 m","外侧板","内壳板","静矩 m³","正 / 负剪应力 MPa"],
      a.bands.map(b=>[pair([b.lo,b.hi]),num(b.z),b.outer,b.inner,num(b.s,6),pair(b.tau,2)]));
    const b = table(["纵骨","中拱 / 中垂工作压应力 MPa","中拱 柱 / 扭 / 腹","中垂 柱 / 扭 / 腹","面板宽厚比利用比","最大利用比"],
      a.bone.map((b,i)=>[d.model.bones[i].id,pair(b.compress,3),pair(b.buck[0],6),pair(b.buck[1],6),
        b.flange===0?"—":ratio(b.flange,5),ratio(Math.max(...b.buck.flat(),b.flange),8)]));
    return details("板格压屈与剪屈",p)+details("内外壳分段剪切计算",shear)+details("纵骨柱屈曲、扭屈曲和腹板局部屈曲",b);
  }
  function overview() {
    const last = d.final ?? d.rounds.at(-1).data;
    const metrics=[["最终毛面积",d.final?value(last.section.gross,6)+" m²":"—"],
                   ["相对合规基准减幅",d.improvement==null?"—":value(100*d.improvement,3)+"%"],
                   ["最大总纵弯曲比",value(last.ratios.bend,5)],["最大纵骨屈曲比",value(last.ratios.bone_buck,5)]];
    main.innerHTML=card("计算总览",
      '<p class="muted">输入来源 '+esc(d.input_name)+' · 独立载荷组</p><p>'+status(Boolean(d.final),d.status_text)+'</p>'+
      '<div class="cards">'+metrics.map(([label,val])=>'<div class="metric"><span>'+label+'</span><strong>'+val+'</strong></div>').join("")+
      '</div><p>板段 '+d.model.plates.length+' 项，纵骨编号 '+d.model.bones.length+' 个。图形可切换初选、基准和最终尺寸。</p>')+
      geometry(d.final??d.initial)+card("设计输入与波浪载荷",input_table())+
      (d.layout ? card("自定义构件布置",layout_table()) : "");
    return draw_section(d.final??d.initial);
  }
  function baseline() {
    const rows=d.rounds;
    main.innerHTML=card("分轮调整与可行基准",
      '<p>按各轮超限的方向和构件更新板厚或型材，再重新计算中和轴、抗剪板列与各项利用比。</p>'+
      table(["轮次","尺寸变更","毛面积 m²","弯曲","剪切","板压屈","板剪屈","纵骨屈曲","超限项"],
        rows.map(r=>[r.round,r.change,num(r.data.section.gross,6),ratio(r.data.ratios.bend,4),ratio(r.data.ratios.shear,4),
          ratio(r.data.ratios.plate_buck,4),ratio(r.data.ratios.shear_buck,4),ratio(r.data.ratios.bone_buck,4),names(r.data.failed)]))+
      '<div class="toolbar"><label for="round">查看计算轮次</label><select id="round">'+rows.map(r=>'<option>'+r.round+'</option>').join("")+
      '</select></div>')+'<div id="round-detail"></div>';
    const select=main.querySelector("#round"), out=main.querySelector("#round-detail");
    function show() {
      const r=rows.find(r=>r.round===Number(select.value));
      out.innerHTML=card("第 "+r.round+" 轮计算",stage_summary(r.data)+construction(r.data)+stability(r.data));
    }
    select.value=rows.at(-1).round;
    select.addEventListener("change",show);
    show();
  }
  function optimize() {
    if(!d.baseline){main.innerHTML=card("面积优化",'<p>'+esc(d.status_text)+'。已保存基准调整与超限过程。</p>');return;}
    main.innerHTML=card("离散面积优化",
      '<p>依次比较板厚减薄、同组型材换型与关联板列厚度互换。每个表内候选均经完整强度复算，以当前可行方案为起点。</p>'+
      '<p>基准 '+value(d.baseline.section.gross,6)+' m²，最终 '+value(d.final.section.gross,6)+' m²，减幅 '+
      value(d.improvement*100,3)+'%。共记录 '+d.candidates.length+' 个候选。</p>'+
      '<div class="toolbar"><label for="filter">候选筛选</label><select id="filter"><option value="all">全部</option>'+
      '<option value="ok">接受</option><option value="bad">超限</option></select>'+
      '<button id="prev" type="button">上一页</button><button id="next" type="button">下一页</button><span id="pages" class="pagination"></span></div>'+
      '<div id="candidates"></div>');
    const filter=main.querySelector("#filter"),prev=main.querySelector("#prev"),next=main.querySelector("#next");
    let page=0;
    function render() {
      const data=d.candidates.filter(x=>filter.value==="all" || (filter.value==="ok")===x.accept);
      const pages=Math.max(1,Math.ceil(data.length/30));
      page=Math.min(page,pages-1);
      prev.disabled=page===0;next.disabled=page===pages-1;
      main.querySelector("#pages").textContent=(page+1)+" / "+pages+" 页 · "+data.length+" 项";
      const rows=data.slice(page*30,page*30+30).map(x=>{
        const worst=Object.keys(x.ratios).reduce((a,b)=>x.ratios[a]>x.ratios[b]?a:b);
        return [x.id,x.start,x.stage,x.changes,num(x.section.gross,6),d.labels[worst],ratio(x.ratios[worst],8),
                {html:status(x.accept,x.accept?"接受":names(x.failed))}];
      });
      main.querySelector("#candidates").innerHTML=table(["编号","起点","搜索步","尺寸变更","毛面积 m²","控制项","利用比","判定"],rows);
    }
    filter.addEventListener("change",()=>{page=0;render();});
    prev.addEventListener("click",()=>{page--;render();});
    next.addEventListener("click",()=>{page++;render();});
    render();
  }
  function final_summary() {
    if(!d.final){main.innerHTML=card("最终方案",'<p class="fail">'+esc(d.status_text)+'</p><p>基准调整页可查看最后一轮的构件表和超限项。</p>');return;}
    const a=d.final;
    main.innerHTML=geometry(a)+card("最终剖面与强度复核",stage_summary(a))+
      card("最终构件与稳定性计算",construction(a,true)+stability(a));
    return draw_section(a);
  }
  function rules() {
    const explanations=[
      ["船体梁剖面","Zₙ = ΣAᵢzᵢ/ΣAᵢ，I = Σ[Iᶜᵢ + Aᵢ(zᵢ−Zₙ)²]。甲板侧力臂取规范控制点，船底取平板龙骨面。"],
      ["载荷与应力","按 Fr122 的 x/L 查波浪分布系数。弯矩与剪力各自按同号分量相加。σ = Mₜ/(10³W)，τ = FₜS/(Iδ₁)，其中 Mₜ 用 kN·m、Fₜ 用 kN、W 与 S 用 m³、I 用 m⁴、δ₁ 用 mm。"],
      ["有效厚度与屈曲","局部选型用设计板厚。板压屈、剪屈和纵骨屈曲按减薄净厚计算。工作压应力、临界应力和控制利用比见相应阶段表格。"],
      ["离散搜索","按局部尺寸起算。基准调整最多 "+d.search_limits.rounds+" 轮，试选板厚上限 "+d.search_limits.plate_mm+" mm；局部规范下限优先。对可行基准逐列扫描、尝试型材和板列联动。"]
    ];
    main.innerHTML=card("采用依据",table(["条款 / 规格表","本项目用法","源 PDF 页"],d.references))+
      card("主要计算方法",table(["项目","方法"],explanations))+
      card("项目口径与图纸待定项",'<ul class="notes">'+d.assumptions.map(s=>"<li>"+esc(s)+"</li>").join("")+"</ul>");
  }

  let dispose;
  return section => {
    dispose?.();
    dispose = undefined;
    switch (section) {
      case "overview": dispose = overview(); break;
      case "loads": main.innerHTML = card("设计输入与波浪载荷", input_table()); break;
      case "initial":
        main.innerHTML = card("局部初选及首次校核", stage_summary(d.initial)) +
                         card("初选构件与稳定性计算", construction(d.initial) + stability(d.initial));
        break;
      case "baseline": baseline(); break;
      case "opt": optimize(); break;
      case "final": dispose = final_summary(); break;
      case "rules": rules(); break;
      default: main.replaceChildren();
    }
  };
}

export { create_report, report_sections };
