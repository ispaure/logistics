/* Graph geometry stays on the GPU. Each layout update transfers only XY pairs. */
function neuralViewRenderer(canvas) {
  const gl = canvas.getContext("webgl2", {
    alpha: true,
    antialias: true,
    depth: false,
    preserveDrawingBuffer: false,
    powerPreference: "high-performance"
  });
  if (!gl)
    return null;
  const header = "#version 300 es\nprecision highp float;\nprecision highp int;\n";
  const common = "uniform sampler2D coords;uniform int stride;uniform vec2 resolution,pan;" +
      "uniform float zoom,dpr;vec2 point(int i){return texelFetch(coords,ivec2(i%stride,i/stride),0).xy*zoom+pan;}" +
      "vec4 clip(vec2 p){return vec4(2.*p/resolution*vec2(1.,-1.),0.,1.);}";
  function program(v, f) {
    const p = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, header + source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS))
        throw Error(gl.getShaderInfoLog(shader));
      gl.attachShader(p, shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS))
      throw Error(gl.getProgramInfoLog(p));
    return p;
  }
  const node = program(
      common +
          "layout(location=0) in vec4 style;out vec3 tint;flat out int focus;uniform int selected;uniform float scale;" +
          "void main(){int i=gl_VertexID;gl_Position=clip(point(i));focus=int(i==selected);" +
          "gl_PointSize=clamp(style.a*2.*pow(zoom,.78)*dpr*scale+float(focus)*5.*dpr,2.*dpr,84.*dpr);tint=style.rgb;}",
      "in vec3 tint;flat in int focus;out vec4 outColor;void main(){float r=length(2.*gl_PointCoord-1.);" +
          "if(r>1.)discard;vec3 color=(focus==1 && r>.70)?vec3(.98,.72,.22):tint;outColor=vec4(color,1.-smoothstep(.92,1.,r));}");
  const link = program(
      common +
          "layout(location=0) in uvec2 ids;uniform float width;uniform int arrows,selected;flat out int focused;" +
          "void main(){int a=int(ids.x),b=int(ids.y);vec2 p=point(a),q=point(b),delta=q-p;" +
          "vec2 u=delta/max(length(delta),.001),n=vec2(-u.y,u.x);int k=gl_VertexID;" +
          "focused=int(a==selected||b==selected);float w=(width+float(focused))*.5;vec2 v;" +
          "if(k<6){bool end=k==2||k==3||k==5;float s=(k==0||k==2||k==3)?-1.:1.;v=(end?q:p)+s*n*w;}" +
          "else{vec2 tip=mix(p,q,.71);v=arrows==0?tip:(k==6?tip:tip-u*(5.+2.*w)+n*(k==7?1.:-1.)*(2.5+w));}gl_Position=clip(v);}",
      "flat in int focused;uniform vec3 ink,accent;uniform float edgeAlpha;out vec4 outColor;void main(){outColor=focused==1?vec4(accent,.95):vec4(ink,edgeAlpha);}");
  const texture = gl.createTexture(), geometry = gl.createBuffer(), endpoints = gl.createBuffer();
  const nodes = gl.createVertexArray(), edges = gl.createVertexArray();
  gl.bindVertexArray(nodes);
  gl.bindBuffer(gl.ARRAY_BUFFER, geometry);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 0, 0);
  gl.bindVertexArray(edges);
  gl.bindBuffer(gl.ARRAY_BUFFER, endpoints);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribIPointer(0, 2, gl.UNSIGNED_INT, 0, 0);
  gl.vertexAttribDivisor(0, 1);
  gl.bindVertexArray(null);
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  gl.enable(gl.BLEND);
  // The canvas compositor expects premultiplied RGB and the original coverage alpha.
  gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  let count = 0, edgeCount = 0, stride = 1, xy;
  const max = gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const names = [
    "coords", "stride", "resolution", "pan", "zoom", "dpr", "selected", "width", "arrows", "scale",
    "ink", "accent", "edgeAlpha"
  ];
  const locations = new Map([node, link].map(
      p => [p, Object.fromEntries(names.map(n => [n, gl.getUniformLocation(p, n)]))]));
  function scene(m) {
    count = m.count;
    edgeCount = m.edgeCount;
    xy = null;
    stride = Math.max(1, Math.min(max, count));
    gl.bindBuffer(gl.ARRAY_BUFFER, geometry);
    gl.bufferData(gl.ARRAY_BUFFER, m.attributes, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, endpoints);
    gl.bufferData(gl.ARRAY_BUFFER, m.endpoints, gl.STATIC_DRAW);
    gl.texImage2D(
        gl.TEXTURE_2D, 0, gl.RG32F, stride, Math.max(1, Math.ceil(count / stride)), 0, gl.RG,
        gl.FLOAT, null);
  }
  function frame(m) {
    xy = m.xy;
    const full = Math.floor(count / stride), tail = count % stride;
    if (full)
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, stride, full, gl.RG, gl.FLOAT, xy, 0);
    if (tail)
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, full, tail, 1, gl.RG, gl.FLOAT, xy, full * stride * 2);
  }
  // Track the CSS size from resize notifications so painting never forces layout.
  let cssWidth = 0, cssHeight = 0;
  const sizer = typeof ResizeObserver === "function" ? new ResizeObserver(entries => {
    const box = entries[entries.length - 1].contentRect;
    cssWidth = box.width;
    cssHeight = box.height;
  }) : null;
  sizer?.observe(canvas);
  function paint(cam, s, selected, layer, navigating = false) {
    let width = cssWidth, height = cssHeight;
    if (!width || !height)
      ({width, height} = canvas.getBoundingClientRect());
    // A dense moving plot samples at CSS resolution. Text and controls stay
    // at native resolution, and a stationary plot draws at the full ratio.
    const denseMotion = navigating && (count >= 1000 || edgeCount >= 3000);
    const dpr = Math.min(denseMotion ? 1 : 2, devicePixelRatio || 1);
    const w = Math.max(1, Math.round(width * dpr)), h = Math.max(1, Math.round(height * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    if (!xy || !count)
      return;
    for (const p of (layer === "nodes" ? [node] : layer === "links" ? [link] : [link, node])) {
      gl.useProgram(p);
      const u = locations.get(p);
      gl.uniform2f(u.resolution, width, height);
      gl.uniform2f(u.pan, cam.x, cam.y);
      gl.uniform1f(u.zoom, cam.z);
      gl.uniform1f(u.dpr, dpr);
      gl.uniform1i(u.selected, selected);
      gl.uniform1i(u.stride, stride);
      gl.uniform1i(u.coords, 0);
      if (p === link) {
        gl.uniform3f(u.ink, ...(s.dark ? [.58, .64, .68] : [.38, .47, .52]));
        gl.uniform3f(u.accent, ...(s.dark ? [.72, .83, 1] : [.15, .35, .60]));
        gl.uniform1f(
            u.edgeAlpha, selected >= 0 ? .08 : Math.max(.12, .45 / Math.sqrt(1 + edgeCount / 600)));
        gl.uniform1f(u.width, s.width);
        gl.uniform1i(u.arrows, +s.arrows);
        gl.bindVertexArray(edges);
        gl.drawArraysInstanced(gl.TRIANGLES, 0, s.arrows ? 9 : 6, edgeCount);
      } else {
        gl.uniform1f(u.scale, s.size);
        gl.bindVertexArray(nodes);
        gl.drawArrays(gl.POINTS, 0, count);
      }
    }
    gl.bindVertexArray(null);
  }
  const ext = gl.getExtension("WEBGL_debug_renderer_info");
  function coverage() {
    const pixels = new Uint8Array(canvas.width * canvas.height * 4);
    gl.readPixels(0, 0, canvas.width, canvas.height, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    let drawn = 0;
    for (let i = 3; i < pixels.length; i += 4)
      if (pixels[i] > 16)
        drawn++;
    return drawn;
  }
  return {
    scene,
    frame,
    paint,
    renderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
    version: gl.getParameter(gl.VERSION),
    read: () => gl.getError(),
    coverage,
    close() {
      sizer?.disconnect();
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    }
  };
}
