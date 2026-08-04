import { useEffect } from 'react';
import { inputsFromScene } from './useEvalCompareData';
import { mockImagesFor, mockModalKeyForScene } from '../warTrauma/constants';

/** 演示模式：按当前案例场景自动预置对应模态样本图（CT 等多张时全部灌入） */
export default function useMockInputs(mockMode, scene, setInputs, setUploadOrder, demoCaseId, evalBundle = null, refreshEpoch = 0) {
  useEffect(() => {
    if (!mockMode) {
      setInputs((prev) => {
        const next = {};
        let changed = false;
        Object.entries(prev).forEach(([k, v]) => {
          if (v?.isMock) changed = true;
          else next[k] = v;
        });
        if (changed) {
          setUploadOrder((order) => order.filter((k) => next[k]));
        }
        return changed ? next : prev;
      });
      return;
    }

    const evalStage = evalBundle?.stages?.[scene];
    if (evalStage) {
      const { inputs: mockInputs, uploadOrder: mockOrder } = inputsFromScene(evalStage);
      setInputs((prev) => {
        const kept = {};
        Object.entries(prev).forEach(([k, v]) => {
          if (!v?.isMock) kept[k] = v;
        });
        Object.entries(mockInputs).forEach(([k, v]) => {
          kept[k] = { ...v, mockName: '演示样本' };
        });
        const order = [
          ...mockOrder.filter((k) => kept[k]),
          ...Object.keys(kept).filter((k) => !mockOrder.includes(k)),
        ];
        setUploadOrder(order);

        const samePreviews = (a, b) => {
          const pa = a?.previews?.length ? a.previews : (a?.preview ? [a.preview] : []);
          const pb = b?.previews?.length ? b.previews : (b?.preview ? [b.preview] : []);
          return pa.length === pb.length && pa.every((x, i) => x === pb[i]);
        };
        const unchanged = Object.keys(kept).length === Object.keys(prev).length
          && Object.entries(kept).every(([k, v]) => (
            samePreviews(prev[k], v) && !!prev[k]?.isMock === !!v.isMock && !!prev[k]?.file === !!v.file
          ));
        return unchanged ? prev : kept;
      });
      return;
    }

    const mockKey = mockModalKeyForScene(scene, demoCaseId);
    const previews = mockKey ? mockImagesFor(mockKey, scene, demoCaseId) : [];
    const preview = previews[0] || '';
    setInputs((prev) => {
      const kept = {};
      Object.entries(prev).forEach(([k, v]) => {
        if (!v?.isMock) kept[k] = v;
      });
      if (mockKey && preview) {
        const n = previews.length;
        kept[mockKey] = {
          preview,
          previews,
          isMock: true,
          mockName: n > 1 ? `演示样本 · ${n} 张` : '演示样本',
        };
      }
      const order = mockKey && preview
        ? [mockKey, ...Object.keys(kept).filter((k) => k !== mockKey)]
        : Object.keys(kept);
      setUploadOrder(order);

      const samePreviews = (a, b) => {
        const pa = a?.previews?.length ? a.previews : (a?.preview ? [a.preview] : []);
        const pb = b?.previews?.length ? b.previews : (b?.preview ? [b.preview] : []);
        return pa.length === pb.length && pa.every((x, i) => x === pb[i]);
      };
      const unchanged = Object.keys(kept).length === Object.keys(prev).length
        && Object.entries(kept).every(([k, v]) => (
          samePreviews(prev[k], v) && !!prev[k]?.isMock === !!v.isMock && !!prev[k]?.file === !!v.file
        ));
      return unchanged ? prev : kept;
    });
  }, [mockMode, scene, demoCaseId, evalBundle, refreshEpoch, setInputs, setUploadOrder]);
}
