// Visão 3D do PC, feita só com formas simples do Three.js (nenhum arquivo externo é carregado).
import * as THREE from "/three.module.min.js";
import { GLTFLoader } from "/GLTFLoader.js";

const BASE = 0x3b3b44;
const DARK = 0x23232a;
const LIGHT = 0x6a6a76;
const LABELS = {
  cpu: "Processador", gpu: "Placa de vídeo", ram: "Memória RAM",
  storage: "Armazenamento", motherboard: "Placa-mãe", psu: "Fonte",
};
// Para onde cada peça "sai" na vista explodida.
const EXPLODE = {
  cpu: [0, 1.8, 1.4], gpu: [0, -0.4, 2.6], ram: [2.0, 0.8, 1.4],
  storage: [-2.0, 1.4, 1.2], psu: [0, -2.0, 0.4], motherboard: [0, 0, -1.4],
};

function mat(color) {
  return new THREE.MeshStandardMaterial({ color, roughness: 0.55, metalness: 0.25 });
}

function box(w, h, d, color, x, y, z) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat(color));
  mesh.position.set(x, y, z);
  return mesh;
}

function fan(radius, x, y, z) {
  const group = new THREE.Group();
  const ring = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, 0.08, 40), mat(DARK));
  ring.rotation.x = Math.PI / 2;
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(radius * 0.28, radius * 0.28, 0.12, 24), mat(LIGHT));
  hub.rotation.x = Math.PI / 2;
  group.add(ring, hub);
  for (let i = 0; i < 7; i++) {
    const blade = box(radius * 0.62, 0.12, 0.05, LIGHT, 0, 0, 0.05);
    blade.position.set(Math.cos((i * 2 * Math.PI) / 7) * radius * 0.5, Math.sin((i * 2 * Math.PI) / 7) * radius * 0.5, 0.05);
    blade.rotation.z = (i * 2 * Math.PI) / 7 + 0.5;
    group.add(blade);
  }
  group.position.set(x, y, z);
  return group;
}

function build() {
  const parts = {};
  const make = (name) => {
    const g = new THREE.Group();
    g.userData.component = name;
    g.userData.home = new THREE.Vector3();
    parts[name] = g;
    return g;
  };

  const mb = make("motherboard");
  mb.add(box(6, 7, 0.1, 0x2c2c33, 0, 0, 0));
  mb.add(box(0.9, 0.9, 0.05, DARK, -0.4, 1.4, 0.08));

  const cpu = make("cpu");
  cpu.add(box(1, 1, 0.14, 0x9a9aa6, -0.4, 1.4, 0.18));
  const cooler = new THREE.Mesh(new THREE.CylinderGeometry(0.85, 0.85, 0.7, 40), mat(BASE));
  cooler.rotation.x = Math.PI / 2;
  cooler.position.set(-0.4, 1.4, 0.6);
  cpu.add(cooler, fan(0.62, -0.4, 1.4, 0.98));

  const ram = make("ram");
  ram.add(box(0.2, 2.7, 0.38, BASE, 1.4, 1.4, 0.25), box(0.2, 2.7, 0.38, BASE, 1.78, 1.4, 0.25));
  ram.add(box(0.2, 0.3, 0.4, LIGHT, 1.4, 2.65, 0.25), box(0.2, 0.3, 0.4, LIGHT, 1.78, 2.65, 0.25));

  const storage = make("storage");
  storage.add(box(1.7, 0.38, 0.07, 0x4a4a55, -2.0, 2.5, 0.1), box(0.3, 0.38, 0.1, LIGHT, -2.75, 2.5, 0.12));

  const gpu = make("gpu");
  gpu.add(box(5.4, 1.8, 0.7, BASE, -0.2, -1.2, 0.55));
  gpu.add(fan(0.62, -1.6, -1.2, 0.95), fan(0.62, 0.7, -1.2, 0.95));

  const psu = make("psu");
  psu.add(box(5.6, 1.2, 1.5, 0x2a2a31, 0, -3.1, 0.8));
  psu.add(fan(0.45, 0, -3.1, 1.58));

  for (const g of Object.values(parts)) g.userData.home.copy(g.position);
  return parts;
}


// Modelos reais (Poly Pizza, autor "dook"). Se algum não carregar, ficam as formas simples.
const MODELS = [
  { component: "gpu", url: "/models/gpu.glb", order: ["x", "y", "z"], length: 5.4, at: [-0.2, -1.2], minZ: 0.1 },
  { component: "ram", url: "/models/ram.glb", order: ["y", "z", "x"], length: 2.7, at: [1.35, 1.4], minZ: 0.08 },
  { component: "ram", url: "/models/ram.glb", order: ["y", "z", "x"], length: 2.7, at: [1.95, 1.4], minZ: 0.08 },
  { component: "storage", url: "/models/ssd.glb", order: ["x", "y", "z"], length: 1.9, at: [-2.0, 2.5], minZ: 0.08 },
];
const AXIS = { x: 0, y: 1, z: 2 };

// Gira o modelo para que o maior lado vá para o eixo order[0], o do meio para order[1], e o menor para order[2].
function placeModel(model, cfg) {
  const size = new THREE.Box3().setFromObject(model).getSize(new THREE.Vector3());
  const dims = [size.x, size.y, size.z];
  const idx = [0, 1, 2].sort((a, b) => dims[b] - dims[a]);
  const m = new THREE.Matrix4();
  const e = new Array(9).fill(0);
  idx.forEach((oldAxis, k) => {
    e[AXIS[cfg.order[k]] * 3 + oldAxis] = 1;
  });
  m.set(e[0], e[1], e[2], 0, e[3], e[4], e[5], 0, e[6], e[7], e[8], 0, 0, 0, 0, 1);
  if (m.determinant() < 0) {
    const row = AXIS[cfg.order[2]];
    for (let c = 0; c < 3; c++) e[row * 3 + c] *= -1;
    m.set(e[0], e[1], e[2], 0, e[3], e[4], e[5], 0, e[6], e[7], e[8], 0, 0, 0, 0, 1);
  }
  const holder = new THREE.Group();
  holder.add(model);
  holder.quaternion.setFromRotationMatrix(m);
  holder.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(holder);
  const dim = box.getSize(new THREE.Vector3());
  const scale = cfg.length / Math.max(dim.getComponent(AXIS[cfg.order[0]]), 1e-6);
  holder.scale.setScalar(scale);
  holder.updateMatrixWorld(true);
  const fit = new THREE.Box3().setFromObject(holder);
  const center = fit.getCenter(new THREE.Vector3());
  holder.position.set(cfg.at[0] - center.x, cfg.at[1] - center.y, cfg.minZ - fit.min.z);
  return holder;
}

async function loadModels(parts, onDone) {
  const loader = new GLTFLoader();
  const cache = new Map();
  const cleared = new Set();
  for (const cfg of MODELS) {
    try {
      if (!cache.has(cfg.url)) cache.set(cfg.url, await loader.loadAsync(cfg.url));
      const gltf = cache.get(cfg.url);
      const group = parts[cfg.component];
      if (!cleared.has(cfg.component)) {
        cleared.add(cfg.component);
        for (const child of [...group.children]) group.remove(child);
      }
      group.add(placeModel(gltf.scene.clone(true), cfg));
    } catch (error) {
      // mantém a forma simples dessa peça
    }
  }
  onDone();
}

function setHighlight(group, on, hover) {
  group.traverse((o) => {
    if (!o.isMesh) return;
    const m = o.material;
    if (!m || !m.emissive) return;
    if (!m.userData.base) m.userData.base = m.color.clone();
    m.emissive.setHex(on ? 0xffffff : hover ? 0x888899 : 0x000000);
    m.emissiveIntensity = on ? 0.16 : hover ? 0.1 : 0;
    m.color.copy(m.userData.base);
  });
}

export function createViewer(container, onSelect) {
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  } catch (error) {
    return null;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  container.appendChild(renderer.domElement);
  renderer.domElement.setAttribute("aria-label", "PC em 3D. Arraste para girar; clique numa peça para selecioná-la.");

  const label = document.createElement("div");
  label.className = "viewer-label";
  container.appendChild(label);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 100);
  scene.add(new THREE.AmbientLight(0xffffff, 0.8));
  const key = new THREE.DirectionalLight(0xffffff, 2.2);
  key.position.set(5, 8, 10);
  scene.add(key);
  const rim = new THREE.DirectionalLight(0x8899ff, 0.9);
  rim.position.set(-6, -2, -4);
  scene.add(rim);

  const world = new THREE.Group();
  world.position.y = -0.1;
  scene.add(world);
  const parts = build();
  for (const g of Object.values(parts)) world.add(g);
  const frame = new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(6.6, 8.4, 3)),
    new THREE.LineBasicMaterial({ color: 0x4a4a55 }),
  );
  frame.position.set(0, -0.1, 1.0);
  world.add(frame);

  let yaw = 0.55, pitch = 0.18, dist = 20.5;
  let selected = null, hovered = null;
  let exploded = 0, explodedTarget = 0;
  let spin = true;
  let frameRequested = false;

  function layout() {
    for (const [name, g] of Object.entries(parts)) {
      const o = EXPLODE[name];
      g.position.set(g.userData.home.x + o[0] * exploded, g.userData.home.y + o[1] * exploded, g.userData.home.z + o[2] * exploded);
    }
  }
  function frameCamera() {
    camera.position.set(
      Math.sin(yaw) * Math.cos(pitch) * dist,
      Math.sin(pitch) * dist,
      Math.cos(yaw) * Math.cos(pitch) * dist,
    );
    camera.lookAt(0, -0.1, 0.8);
  }
  function draw() {
    frameRequested = false;
    let again = false;
    if (Math.abs(explodedTarget - exploded) > 0.002) {
      exploded += (explodedTarget - exploded) * 0.14;
      again = true;
    } else exploded = explodedTarget;
    if (spin) {
      yaw += 0.004;
      again = true;
    }
    layout();
    frameCamera();
    renderer.render(scene, camera);
    if (again && !document.hidden) request();
  }
  function request() {
    if (frameRequested) return;
    frameRequested = true;
    requestAnimationFrame(draw);
  }

  function refreshHighlight() {
    for (const [name, g] of Object.entries(parts)) setHighlight(g, name === selected, name === hovered && name !== selected);
    const shown = hovered || selected;
    label.textContent = shown ? LABELS[shown] : "";
    request();
  }

  function resize() {
    const w = Math.max(container.clientWidth, 1);
    const h = Math.max(container.clientHeight, 1);
    renderer.setSize(w, h, false);
    renderer.domElement.style.width = "100%";
    renderer.domElement.style.height = "100%";
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    request();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(container);

  const ray = new THREE.Raycaster();
  function pick(event) {
    const rect = renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1,
    );
    ray.setFromCamera(ndc, camera);
    const hit = ray.intersectObjects(world.children, true)[0];
    let node = hit ? hit.object : null;
    while (node && !node.userData.component) node = node.parent;
    return node ? node.userData.component : null;
  }

  let dragging = false, moved = 0, lastX = 0, lastY = 0;
  const el = renderer.domElement;
  el.style.touchAction = "none";
  el.addEventListener("pointerdown", (e) => {
    dragging = true; moved = 0; lastX = e.clientX; lastY = e.clientY; spin = false;
    el.setPointerCapture(e.pointerId);
  });
  el.addEventListener("pointermove", (e) => {
    if (dragging) {
      const dx = e.clientX - lastX, dy = e.clientY - lastY;
      moved += Math.abs(dx) + Math.abs(dy);
      yaw -= dx * 0.008;
      pitch = Math.max(-0.9, Math.min(1.1, pitch + dy * 0.008));
      lastX = e.clientX; lastY = e.clientY;
      request();
    } else {
      const name = pick(e);
      if (name !== hovered) {
        hovered = name;
        el.style.cursor = name ? "pointer" : "grab";
        refreshHighlight();
      }
    }
  });
  el.addEventListener("pointerup", (e) => {
    dragging = false;
    if (moved < 5) {
      const name = pick(e);
      if (name) onSelect(name);
    }
  });
  el.addEventListener("pointerleave", () => {
    if (hovered) { hovered = null; refreshHighlight(); }
  });
  el.addEventListener("wheel", (e) => {
    e.preventDefault();
    dist = Math.max(10, Math.min(30, dist + e.deltaY * 0.01));
    request();
  }, { passive: false });
  el.style.cursor = "grab";

  frameCamera();
  layout();
  resize();
  refreshHighlight();
  loadModels(parts, refreshHighlight);

  return {
    select(name) { selected = name; refreshHighlight(); },
    setExploded(on) { explodedTarget = on ? 1 : 0; request(); },
  };
}
