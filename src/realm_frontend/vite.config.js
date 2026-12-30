import { fileURLToPath, URL } from 'url';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';
import environment from 'vite-plugin-environment';
import dotenv from 'dotenv';
import { execSync } from 'child_process';
import { readFileSync } from 'fs';
import { fileSizeLimit, manualChunks } from './scripts/chunks.mjs';
import { inPageExtensions } from './scripts/in-page-extensions';

dotenv.config({ path: '../../.env' });

// Get build-time values for local development
function getBuildTimeValues() {
  let version = 'dev';
  let commitHash = 'local';
  const buildTime = new Date().toISOString().replace('T', ' ').substring(0, 19);
  
  try {
    version = readFileSync('../../version.txt', 'utf-8').trim();
  } catch (e) {
    // version.txt not found, use default
  }
  
  try {
    commitHash = execSync('git rev-parse --short HEAD', { encoding: 'utf-8' }).trim();
  } catch (e) {
    // git not available, use default
  }
  
  return { version, commitHash, buildTime };
}

const buildValues = getBuildTimeValues();

// The extensions this build lets run inside the realm page (scripts/in-page-extensions.ts).
const inPage = inPageExtensions(
  process.env.REALMS_PACKAGES_LOCK || '',
  fileURLToPath(new URL('./release-lists', import.meta.url)),
);

/** True when the bundle may include II-bypass / deterministic test identities. */
function realmsTestBuild(command) {
  if (process.env.REALMS_BUILD_VARIANT === 'test') return true;
  // `npm run dev` / `vite dev` — keep test identities available locally.
  if (command === 'serve') return true;
  return false;
}

export default defineConfig(({ command }) => {
  const testBuild = realmsTestBuild(command);

  return {
  build: {
    emptyOutDir: true,
    rollupOptions: { output: { manualChunks } },
    // Minimize build output
    minify: true,
    reportCompressedSize: false,
  },
  logLevel: 'error', // Only show errors
  define: {
    '__BUILD_VERSION__': JSON.stringify(buildValues.version),
    '__BUILD_COMMIT__': JSON.stringify(buildValues.commitHash),
    '__BUILD_TIME__': JSON.stringify(buildValues.buildTime),
    '__REALMS_TEST_BUILD__': testBuild,
    '__IN_PAGE_EXTENSIONS__': JSON.stringify(inPage),
  },
  optimizeDeps: {
    esbuildOptions: {
      define: {
        global: "globalThis",
        __REALMS_TEST_BUILD__: String(testBuild),
      },
    },
    include: [
      '@icp-sdk/core/agent',
      '@icp-sdk/core/principal',
      '@icp-sdk/auth/client',
      '@icp-sdk/core/identity',
      '@icp-sdk/core/candid'
    ]
  },
  plugins: [
    sveltekit(),
    environment("all", { prefix: "CANISTER_" }),
    environment("all", { prefix: "DFX_" }),
    fileSizeLimit(),
  ],
  worker: { format: 'es' },
  resolve: {
    alias: [
      {
        find: "declarations",
        replacement: fileURLToPath(
          new URL("../declarations", import.meta.url)
        ),
      },
    ],
    dedupe: ['@icp-sdk/core'],
  },
  server: {
    fs: {
      allow: [
        'assets/images', // Add this directory
      ],
    },
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:4943',
        changeOrigin: true,
      },
    },
  },
};
});
