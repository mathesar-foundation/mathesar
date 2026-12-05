<script lang="ts">
  import type { ComponentProps } from 'svelte';

  import { getTabularDataStoreFromContext } from '@mathesar/stores/table-data';
  import type { Dropdown } from '@mathesar-component-library';

  import TableFilter from './record-operations/filter/TableFilter.svelte';
  import GroupDropdown from './record-operations/group/GroupDropdown.svelte';
  import SortDropdown from './record-operations/sort/SortDropdown.svelte';

  const dropdownProps: Partial<ComponentProps<Dropdown>> = {
    // The buttons sit at the right edge of the record page, so the
    // dropdowns must open end-aligned: with the default `bottom-start`
    // placement a wide dropdown (e.g. the filter form) extends past the
    // right edge of the viewport and the page overflows horizontally.
    // `top-end` comes before the `start` variations so that Popper keeps
    // the end alignment when it flips the dropdown above the trigger.
    placements: ['bottom-end', 'top-end'],
    size: 'small',
  };

  const tabularData = getTabularDataStoreFromContext();

  $: ({ meta } = $tabularData);
  $: ({ sorting, grouping } = meta);
</script>

<div class="mini-actions-pane">
  <TableFilter {...dropdownProps} />
  <SortDropdown {sorting} {...dropdownProps} />
  <GroupDropdown {grouping} {...dropdownProps} />
</div>

<style>
  .mini-actions-pane {
    display: grid;
    grid-auto-flow: column;
    gap: 0.5rem;
  }
</style>
