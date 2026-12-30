/* ElvoLabs WebGL 3D Hero Scene — Lightweight Three.js Emerald & Champagne-Gold Orbital Lattice
 * Gracefully degrades if WebGL/Three.js is unavailable. Respects prefers-reduced-motion & tab visibility. */
(() => {
  'use strict';
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  function bootScene() {
    const canvas = document.getElementById('hero-webgl');
    if (!canvas || !window.THREE) return;
    const THREE = window.THREE;

    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'low-power' });
    } catch { return; }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setSize(window.innerWidth, window.innerHeight);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(48, window.innerWidth / window.innerHeight, 0.1, 100);
    camera.position.set(0, 0, 14);

    const group = new THREE.Group();
    scene.add(group);

    // Subtle emerald wireframe icosahedron core
    const coreGeo = new THREE.IcosahedronGeometry(3.2, 1);
    const coreMat = new THREE.MeshBasicMaterial({
      color: 0x10b981, wireframe: true, transparent: true, opacity: 0.16,
    });
    const coreMesh = new THREE.Mesh(coreGeo, coreMat);
    group.add(coreMesh);

    // Champagne-gold inner ring
    const ringGeo1 = new THREE.TorusGeometry(4.5, 0.018, 12, 128);
    const ringMat1 = new THREE.MeshBasicMaterial({ color: 0xd4af6a, transparent: true, opacity: 0.34 });
    const ring1 = new THREE.Mesh(ringGeo1, ringMat1);
    ring1.rotation.x = Math.PI * 0.36;
    ring1.rotation.y = Math.PI * 0.14;
    group.add(ring1);

    // Emerald outer orbital ring
    const ringGeo2 = new THREE.TorusGeometry(5.6, 0.014, 12, 140);
    const ringMat2 = new THREE.MeshBasicMaterial({ color: 0x34d399, transparent: true, opacity: 0.22 });
    const ring2 = new THREE.Mesh(ringGeo2, ringMat2);
    ring2.rotation.x = -Math.PI * 0.3;
    ring2.rotation.z = Math.PI * 0.2;
    group.add(ring2);

    // Ambient star/node field
    const count = 420;
    const positions = new Float32Array(count * 3);
    const colors = new Float32Array(count * 3);
    const emerald = new THREE.Color(0x34d399);
    const gold = new THREE.Color(0xd4af6a);
    const ivory = new THREE.Color(0xdde4ec);

    for (let i = 0; i < count; i++) {
      const r = 4.2 + Math.random() * 11;
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      positions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      positions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta) * 0.72;
      positions[i * 3 + 2] = r * Math.cos(phi) - 1.5;

      const pick = Math.random();
      const c = pick < 0.45 ? emerald : pick < 0.72 ? gold : ivory;
      colors[i * 3] = c.r; colors[i * 3 + 1] = c.g; colors[i * 3 + 2] = c.b;
    }

    const ptsGeo = new THREE.BufferGeometry();
    ptsGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    ptsGeo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    const ptsMat = new THREE.PointsMaterial({
      size: 0.065, vertexColors: true, transparent: true, opacity: 0.65,
      blending: THREE.AdditiveBlending, depthWrite: false,
    });
    const points = new THREE.Points(ptsGeo, ptsMat);
    group.add(points);

    group.position.set(2.8, 0.2, 0);

    let mx = 0, my = 0, running = true, raf = 0;
    window.addEventListener('pointermove', (e) => {
      mx = (e.clientX / window.innerWidth - 0.5) * 0.45;
      my = (e.clientY / window.innerHeight - 0.5) * 0.3;
    }, { passive: true });

    window.addEventListener('resize', () => {
      const w = window.innerWidth, h = window.innerHeight;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });

    document.addEventListener('visibilitychange', () => {
      running = !document.hidden;
      if (running && !raf) loop();
    });

    const clock = new THREE.Clock();
    function loop() {
      if (!running) { raf = 0; return; }
      raf = requestAnimationFrame(loop);
      const t = clock.getElapsedTime();
      const scrollY = Math.min(window.scrollY / 900, 1.5);

      coreMesh.rotation.y = t * 0.08;
      coreMesh.rotation.x = t * 0.05;
      ring1.rotation.z = t * 0.06;
      ring2.rotation.z = -t * 0.045;
      points.rotation.y = t * 0.025;

      group.rotation.y += (mx - group.rotation.y) * 0.04;
      group.rotation.x += (my + scrollY * 0.25 - group.rotation.x) * 0.04;
      group.position.y = 0.2 - scrollY * 2.2;

      renderer.render(scene, camera);
    }
    loop();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => setTimeout(bootScene, 80));
  } else {
    setTimeout(bootScene, 80);
  }
})();
