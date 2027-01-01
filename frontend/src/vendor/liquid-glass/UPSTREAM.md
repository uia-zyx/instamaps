# Liquid Glass — Vue / InstaMaps integration

The three framework-independent modules in this directory are copied unchanged from
the Liquid Glass upstream source vendored in the user's RustMap Studio:
bilalgursen/liquid-glass, commit 64e81488d06060c6e5d3a4625a25d8fcf31afc0b,
src/components/liquid-glass/controls/glass/{tokens.ts,refractionMap.ts,physics.ts}.
Source verified against uia-zyx/rust-map-studio commit
e3c4fc7798ecb6a91770303f6f2ca6f51fbce116. MIT license retained.

InstaMaps uses the upstream theme tokens, CPU-generated edge displacement map
and analytical press spring in its Vue-compatible DOM adaptation
(`src/photo-theme.ts`, `src/photo-theme.css`). Actual primary navigation,
search and photo action surfaces use the shared glass styling and press motion.
The optional bounded SVG backdrop refraction enhances the desktop top search
where CSS supports it; touch, reduced-motion and unsupported browsers use
the readable static CSS surface. This is not a claim that the original React
kit or its WebGL2 renderer has been ported in full. No WebGPU, runtime network
imports, remote images, or full-page canvas snapshots are required.
