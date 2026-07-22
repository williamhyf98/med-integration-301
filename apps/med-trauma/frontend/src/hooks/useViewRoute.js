import { useCallback, useEffect, useState } from 'react';
import { navigateToView, subscribeViewRoute, viewFromPath } from '../warTrauma/viewRoute';

export default function useViewRoute() {
  const [viewMode, setViewMode] = useState(() => viewFromPath(window.location.pathname));

  useEffect(() => {
    const syncFromUrl = () => {
      setViewMode(viewFromPath(window.location.pathname));
    };
    return subscribeViewRoute(syncFromUrl);
  }, []);

  const selectView = useCallback((id) => {
    setViewMode(navigateToView(id));
  }, []);

  return [viewMode, selectView];
}
